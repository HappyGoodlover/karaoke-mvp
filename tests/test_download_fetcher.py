import logging
from pathlib import Path

import pytest

from download.fetcher import (build_download_plan, download_candidate,
                              normalize_audio)
from search import TrackCandidate
from utils import DownloadError


def test_plan_direct_and_metadata_candidates():
    direct = TrackCandidate(
        source="youtube", title="Chop Suey!", artist="System of a Down",
        duration_sec=210, url="https://youtu.be/1",
        download_url="https://youtu.be/1",
    )
    plan, resolve = build_download_plan(direct)
    assert [entry["download_url"] for entry in plan] == ["https://youtu.be/1"]
    assert resolve == "System of a Down Chop Suey!"

    meta = TrackCandidate(
        source="deezer", title="Chop Suey!", artist="System of a Down",
        duration_sec=210, url="https://deezer/1", download_url=None,
        is_official=True,
    )
    plan2, resolve2 = build_download_plan(meta)
    assert plan2 == [] and resolve2 == "System of a Down Chop Suey!"


def test_plan_uses_playable_alternatives_sorted():
    merged = TrackCandidate(
        source="deezer", title="Chop Suey!", artist="System of a Down",
        duration_sec=210, url="d", download_url=None, is_official=True,
        sources=[
            {"source": "soundcloud", "url": "https://sc/1",
             "download_url": "https://sc/1", "is_official": False,
             "bitrate": 128, "available": True},
            {"source": "youtube", "url": "https://youtu.be/1",
             "download_url": "https://youtu.be/1", "is_official": False,
             "bitrate": 256, "available": True},
        ],
    )
    plan, resolve = build_download_plan(merged)
    assert [entry["source"] for entry in plan] == ["youtube", "soundcloud"]
    assert resolve == "System of a Down Chop Suey!"


def test_download_candidate_falls_back_and_resolves(tmp_path):
    logger = logging.getLogger("karaoke")
    meta = TrackCandidate(
        source="deezer", title="Chop Suey!", artist="System of a Down",
        duration_sec=210, url="d", download_url=None, is_official=True,
    )
    downloaded = []

    def download_fn(entry):
        url = entry.get("url")
        if url == "bad":
            raise DownloadError("скачивание", "HTTP Error 403: Forbidden")
        path = tmp_path / "audio.mp3"
        path.write_bytes(b"x")
        downloaded.append(url)
        return path

    def resolve_fn(query):
        assert query == "System of a Down Chop Suey!"
        return [
            {"url": "bad", "webpage_url": "bad", "title": "bad"},
            {"url": "https://good", "webpage_url": "https://good", "title": "good"},
        ]

    path, used = download_candidate(
        meta, None, tmp_path, logger, resolve_fn=resolve_fn, download_fn=download_fn
    )
    assert path.exists()
    assert used["url"] == "https://good"
    assert downloaded == ["https://good"]


def test_download_candidate_raises_when_all_fail(tmp_path):
    logger = logging.getLogger("karaoke")
    candidate = TrackCandidate(
        source="youtube", title="Song", artist="Artist", duration_sec=100,
        url="https://youtu.be/1", download_url="https://youtu.be/1",
    )

    def always_fail(entry):
        raise DownloadError("скачивание", "HTTP Error 403: Forbidden")

    with pytest.raises(DownloadError) as exc_info:
        download_candidate(
            candidate, None, tmp_path, logger,
            resolve_fn=lambda query: [], download_fn=always_fail,
        )
    assert "403" in exc_info.value.message


def test_normalize_audio_skips_existing_wav(tmp_path):
    source = tmp_path / "source.wav"
    source.write_bytes(b"RIFF")
    assert normalize_audio(source, tmp_path) == source


def test_normalize_audio_converts_to_wav(tmp_path, monkeypatch):
    source = tmp_path / "source.mp3"
    source.write_bytes(b"mp3")
    commands = []

    def fake_run(command, check, capture_output, timeout):
        commands.append(command)
        Path(command[-1]).write_bytes(b"RIFF" + b"0" * 64)
        return None

    monkeypatch.setattr("download.fetcher.shutil.which", lambda name: "ffmpeg")
    monkeypatch.setattr("download.fetcher.subprocess.run", fake_run)
    result = normalize_audio(source, tmp_path)
    assert result == tmp_path / "source.wav" and result.exists()
    assert not source.exists()
    command = commands[0]
    assert "pcm_s16le" in command and "44100" in command


def test_normalize_audio_falls_back_on_error(tmp_path, monkeypatch):
    source = tmp_path / "source.mp3"
    source.write_bytes(b"mp3")
    monkeypatch.setattr("download.fetcher.shutil.which", lambda name: "ffmpeg")

    def boom(*args, **kwargs):
        raise OSError("ffmpeg failed")

    monkeypatch.setattr("download.fetcher.subprocess.run", boom)
    assert normalize_audio(source, tmp_path) == source
    assert source.exists()
