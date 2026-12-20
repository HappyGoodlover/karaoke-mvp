import dataclasses
import json
import logging
import math
import struct
import wave
from pathlib import Path

import pytest
from PIL import Image

from backgrounds import load_background_set, save_background_set
from cache import reset_stage, song_cache_dir
from config import CACHE_SCHEMA, Settings
from downloader import Track
from lyrics_sync import LyricsBundle
from main import run
from utils import sha256_file


def write_tone(path: Path, freq: int = 440, seconds: float = 1.0,
               rate: int = 16000) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    frames = int(rate * seconds)
    samples = [
        int(12000 * math.sin(2 * math.pi * freq * index / rate))
        for index in range(frames)
    ]
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(struct.pack(f"<{frames}h", *samples))
    return target


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    settings = Settings(
        song="Кино - Группа крови",
        cache_dir=tmp_path / "cache",
        output_dir=tmp_path / "output",
        genre="rock",
        fps=12,
        resolution="720p",
    )
    counts = {
        "download": 0,
        "lyrics": 0,
        "separate": 0,
        "align": 0,
        "backgrounds": 0,
        "build": 0,
    }

    def fake_download(settings, song_dir, logger):
        counts["download"] += 1
        path = write_tone(Path(song_dir) / "source.wav")
        return Track("Группа крови", "Кино", 1.0, path)

    def fake_lyrics(settings, track, song_dir, session=None):
        counts["lyrics"] += 1
        return LyricsBundle(
            "Привет\nВторой",
            "[00:00.10]Привет\n[00:00.50]Второй\n",
            "lrclib",
        )

    def fake_separate(source, song_dir, *, device, model, project_root, logger):
        counts["separate"] += 1
        vocals = write_tone(Path(song_dir) / "vocals.wav", 440)
        instrumental = write_tone(Path(song_dir) / "instrumental.wav", 220)
        return vocals, instrumental

    def fake_align(audio, lyrics_txt, out_dir, *, title, artist, lang, model,
                   device, project_root, synced_lrc, logger, runner=None,
                   fallback_audio=None):
        counts["align"] += 1
        lrc = Path(out_dir) / "lyrics.lrc"
        lrc.write_text(
            "[00:00.10]Привет\n[00:00.50]Второй\n", encoding="utf-8"
        )
        return lrc

    def fake_backgrounds(settings, logger, session=None):
        directory = Path(settings.cache_dir) / "backgrounds" / settings.genre
        cached = load_background_set(directory)
        if cached is not None and len(cached.paths) == 3:
            return cached
        counts["backgrounds"] += 1
        directory.mkdir(parents=True, exist_ok=True)
        images = [
            Image.new("RGB", (16, 16), (40 * index, 20, 60))
            for index in range(3)
        ]
        return save_background_set(
            directory, images, [None, None, None], [None, None, None]
        )

    def fake_build(spec, logger=None):
        counts["build"] += 1
        out = Path(spec.output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-mp4")
        return out

    monkeypatch.setattr("main.ensure_environment", lambda settings: None)
    monkeypatch.setattr("main.download_track", fake_download)
    monkeypatch.setattr("main.ensure_reference_lyrics", fake_lyrics)
    monkeypatch.setattr("main.separate", fake_separate)
    monkeypatch.setattr("main.align_with_fallback", fake_align)
    monkeypatch.setattr("main.ensure_backgrounds", fake_backgrounds)
    monkeypatch.setattr("main.build_video", fake_build)
    return settings, counts


def test_pipeline_idempotent_and_separate_reset(pipeline):
    settings, counts = pipeline

    first = run(settings)
    assert first.is_file() and first.suffix == ".mp4"
    assert first == settings.output_dir / "kino-gruppa-krovi_karaoke.mp4"
    assert counts == {
        "download": 1,
        "lyrics": 1,
        "separate": 1,
        "align": 1,
        "backgrounds": 1,
        "build": 1,
    }

    second = run(settings)
    assert second == first
    assert counts == {
        "download": 1,
        "lyrics": 1,
        "separate": 1,
        "align": 1,
        "backgrounds": 1,
        "build": 1,
    }

    reset_stage(settings, "separate")
    third = run(settings)
    assert third.is_file()
    assert counts == {
        "download": 1,
        "lyrics": 1,
        "separate": 2,
        "align": 2,
        "backgrounds": 1,
        "build": 2,
    }


def test_changed_output_dir_rerenders_then_caches(tmp_path, pipeline):
    settings, counts = pipeline
    first = run(settings)
    assert first.is_file() and counts["build"] == 1

    output2 = tmp_path / "output2"
    updated = dataclasses.replace(settings, output_dir=output2)
    second = run(updated)
    assert counts["build"] == 2
    assert second.parent == output2
    assert second.is_file()

    third = run(updated)
    assert third == second
    assert counts["build"] == 2


def test_changed_explicit_output_rerenders_then_caches(tmp_path, pipeline):
    settings, counts = pipeline
    run(settings)
    assert counts["build"] == 1

    explicit = tmp_path / "explicit.mp4"
    updated = dataclasses.replace(settings, output_path=explicit)
    second = run(updated)
    assert counts["build"] == 2
    assert second == explicit
    assert explicit.is_file()

    third = run(updated)
    assert third == explicit
    assert counts["build"] == 2


def test_non_local_download_clears_stale_local_hash(tmp_path, pipeline):
    settings, counts = pipeline
    song_dir = song_cache_dir(settings)
    song_dir.mkdir(parents=True, exist_ok=True)
    (song_dir / "meta.json").write_text(
        json.dumps({"schema": CACHE_SCHEMA, "local_audio_hash": "deadbeef"}),
        encoding="utf-8",
    )

    assert settings.audio_path is None
    run(settings)
    assert counts["download"] == 1
    meta = json.loads((song_dir / "meta.json").read_text(encoding="utf-8"))
    assert "local_audio_hash" not in meta


def test_non_local_cached_source_clears_stale_local_hash(tmp_path, pipeline):
    settings, counts = pipeline
    song_dir = song_cache_dir(settings)
    source = write_tone(song_dir / "source.wav")
    (song_dir / "meta.json").write_text(
        json.dumps({
            "schema": CACHE_SCHEMA,
            "video_id": "abc123",
            "title": "Группа крови",
            "artist": "Кино",
            "duration": 1.0,
            "source_hash": sha256_file(source),
            "local_audio_hash": "deadbeef",
        }),
        encoding="utf-8",
    )

    assert settings.audio_path is None
    run(settings)
    assert counts["download"] == 0
    meta = json.loads((song_dir / "meta.json").read_text(encoding="utf-8"))
    assert "local_audio_hash" not in meta


def test_collapsed_cached_lrc_is_realigned(tmp_path, pipeline):
    settings, counts = pipeline
    run(settings)
    assert counts["align"] == 1 and counts["build"] == 1

    song_dir = song_cache_dir(settings)
    (song_dir / "lyrics.lrc").write_text(
        "[00:20.44]Привет, это длинная строка\n"
        "[00:20.48]Вторая строка для теста\n",
        encoding="utf-8",
    )

    run(settings)
    assert counts["align"] == 2
    assert counts["build"] == 1


def test_pipeline_logs_stage_markers(tmp_path, pipeline):
    settings, _counts = pipeline
    messages = []

    class Collector(logging.Handler):
        def emit(self, record):
            messages.append(record.getMessage())

    handler = Collector()
    karaoke_logger = logging.getLogger("karaoke")
    karaoke_logger.addHandler(handler)
    try:
        run(settings)
        text = "\n".join(messages)
        for number in range(1, 7):
            assert f"[{number}/6]" in text
        messages.clear()
        run(settings)
        text = "\n".join(messages)
        for number in range(1, 7):
            assert f"[{number}/6]" in text
    finally:
        karaoke_logger.removeHandler(handler)


def test_fallback_transcription_when_no_lyrics(tmp_path, pipeline, monkeypatch):
    from lyrics.transcribe import TranscriptionResult
    from utils import LyricsNotFoundError

    settings, counts = pipeline

    def no_lyrics(settings, track, song_dir, session=None):
        raise LyricsNotFoundError("текст", "LRCLIB не нашёл «x»")

    monkeypatch.setattr("main.ensure_reference_lyrics", no_lyrics)

    def fake_transcribe(audio, *, model_name, device, language=None,
                        title=None, artist=None):
        assert Path(audio).name == "vocals.wav"
        return TranscriptionResult(
            text="Привет\nВторой",
            lrc="[00:00.10]<00:00.10>Привет\n[00:00.50]<00:00.50>Второй\n",
            language="ru",
        )

    monkeypatch.setattr("main.transcribe_audio", fake_transcribe)
    out = run(settings)
    assert out.is_file()
    assert counts["lyrics"] == 0 and counts["align"] == 0 and counts["build"] == 1
    song_dir = song_cache_dir(settings)
    assert (song_dir / "lyrics.txt").read_text(encoding="utf-8").strip() == "Привет\nВторой"
    assert (song_dir / "lyrics.lrc").exists()
    meta = json.loads((song_dir / "meta.json").read_text(encoding="utf-8"))
    assert meta.get("lang") == "ru" and meta.get("align_key")
    source = json.loads((song_dir / "lyrics_source.json").read_text(encoding="utf-8"))
    assert source["source"] == "transcribe"

    second = run(settings)
    assert second == out
    assert counts["align"] == 0 and counts["build"] == 1


def test_no_fallback_transcribe_keeps_error(tmp_path, pipeline, monkeypatch):
    from utils import LyricsNotFoundError

    settings, counts = pipeline

    def no_lyrics(settings, track, song_dir, session=None):
        raise LyricsNotFoundError("текст", "LRCLIB не нашёл «x»")

    monkeypatch.setattr("main.ensure_reference_lyrics", no_lyrics)
    settings = dataclasses.replace(settings, fallback_transcribe=False)
    with pytest.raises(LyricsNotFoundError):
        run(settings)
    assert counts["separate"] == 0
