import subprocess, sys, wave
from pathlib import Path

import pytest

from utils import (KaraokeError, SetupError, cache_key, ensure_ffmpeg, probe_duration,
                   resolve_device, run_command, song_slug)

def test_slug_transliterates_cyrillic():
    assert song_slug("Группа крови", "Кино") == "kino-gruppa-krovi"

def test_cache_key_is_stable_and_short():
    a = cache_key("Группа крови", "Кино")
    assert a == cache_key("Группа крови", "Кино")
    assert len(a) == 8
    assert a != cache_key("Группа крови", "Кино (remix)")

def test_run_command_raises_with_output():
    with pytest.raises(KaraokeError) as exc:
        run_command([sys.executable, "-c", "import sys; print('out'); sys.stderr.write('boom'); sys.exit(3)"],
                    stage="тест")
    assert "boom" in exc.value.output
    assert exc.value.stage == "тест"

def test_run_command_check_false_returns_code():
    cp = run_command([sys.executable, "-c", "raise SystemExit(4)"], stage="тест", check=False)
    assert cp.returncode == 4

def test_probe_duration_reads_wave(tmp_path):
    wav = tmp_path / "tone.wav"
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b"\x00\x00" * 8000)
    assert 0.9 < probe_duration(wav) < 1.1

def test_ensure_ffmpeg_uses_shim(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg-src.exe"; fake.write_bytes(b"x")
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr("imageio_ffmpeg.get_ffmpeg_exe", lambda: str(fake))
    result = ensure_ffmpeg(tmp_path)
    assert result == tmp_path / ".bin" / "ffmpeg.exe" and result.exists()

def test_resolve_device(monkeypatch):
    assert resolve_device("cpu") == "cpu"
    monkeypatch.setattr("utils.cuda_available", lambda: False)
    assert resolve_device("auto") == "cpu"
    with pytest.raises(SetupError):
        resolve_device("cuda")
