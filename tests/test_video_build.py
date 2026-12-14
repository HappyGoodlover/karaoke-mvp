import wave
from pathlib import Path
import numpy as np
import pytest
from backgrounds import generate_local_backgrounds
from lyrics_sync import parse_lrc
from video_builder import RenderError, VideoSpec, build_video

pytestmark = pytest.mark.slow

def _tone(path: Path, seconds: float = 6.0, rate: int = 44100) -> None:
    t = np.linspace(0, seconds, int(rate * seconds), endpoint=False)
    data = (np.sin(2 * np.pi * 220 * t) * 12000).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate)
        f.writeframes(data.tobytes())

def test_build_six_second_video(tmp_path):
    audio = tmp_path / "audio.wav"; _tone(audio)
    lrc = parse_lrc("[00:00.50]<00:00.50>Тест <00:01.20>караоке\n[00:03.00]Вторая строка\n", 6.0)
    images = generate_local_backgrounds("rock", (1280, 720), seed=7)
    bgs = []
    for i, img in enumerate(images):
        p = tmp_path / f"bg{i}.jpg"; img.save(p); bgs.append(p)
    spec = VideoSpec(audio_path=audio, lyrics=lrc, backgrounds=bgs,
                     credits=[None, None, None], title="Кино", artist="Группа крови",
                     genre="rock", size=(1280, 720), fps=30,
                     output_path=tmp_path / "out" / "karaoke.mp4")
    result = build_video(spec)
    assert result == spec.output_path and result.exists()
    assert result.stat().st_size > 100_000
    from mutagen import File
    assert 5.5 < File(str(result)).info.length < 6.5
    assert not result.with_suffix(".part.mp4").exists()

def test_empty_lyrics_raises(tmp_path):
    spec = VideoSpec(audio_path=tmp_path / "none.wav", lyrics=[], backgrounds=[],
                     credits=[], title="x", artist=None, genre="pop",
                     size=(320, 180), fps=30, output_path=tmp_path / "x.mp4")
    with pytest.raises(RenderError):
        build_video(spec)
