from pathlib import Path
from types import SimpleNamespace
import pytest
from separator import (SeparationError, build_demucs_command, choose_demucs_model,
                       is_cuda_oom, separate, validate_stems)

def test_model_choice():
    assert choose_demucs_model(None, "cuda") == "htdemucs_ft"
    assert choose_demucs_model(None, "cpu") == "htdemucs"
    assert choose_demucs_model("htdemucs", "cuda") == "htdemucs"

def test_command():
    cmd = build_demucs_command(Path("source.mp3"), Path("demucs"), "htdemucs", "cpu")
    assert cmd[:2] == [cmd[0], "-m"] and cmd[2] == "demucs"
    assert "--two-stems=vocals" in cmd and "-n" in cmd and "htdemucs" in cmd
    assert cmd[-1] == "source.mp3"
    with_segment = build_demucs_command(Path("s.mp3"), Path("o"), "m", "cuda", 7)
    assert with_segment[with_segment.index("--segment") + 1] == "7"
    assert with_segment[-1] == "s.mp3"

def test_cuda_oom_detection():
    assert is_cuda_oom("RuntimeError: CUDA out of memory. Tried to allocate")
    assert is_cuda_oom("torch.cuda.OutOfMemoryError")
    assert not is_cuda_oom("some other error")

def test_validate_missing(tmp_path):
    with pytest.raises(SeparationError):
        validate_stems(tmp_path / "vocals.wav", tmp_path / "instrumental.wav")

def test_fallback_to_cpu(tmp_path, monkeypatch):
    source = tmp_path / "source.mp3"; source.write_bytes(b"x")
    song_dir = tmp_path / "song"; song_dir.mkdir()
    calls = []

    def fake_runner(cmd, **kwargs):
        calls.append((cmd, kwargs))
        device = cmd[cmd.index("-d") + 1]
        if device == "cuda":
            return SimpleNamespace(returncode=1, stdout="", stderr="CUDA out of memory")
        model = cmd[cmd.index("-n") + 1]
        out = Path(cmd[cmd.index("--out") + 1]) / model / "source"
        out.mkdir(parents=True)
        (out / "vocals.wav").write_bytes(b"RIFF")
        (out / "no_vocals.wav").write_bytes(b"RIFF")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("separator.validate_stems", lambda v, i: None)
    vocals, instrumental = separate(source, song_dir, device="cuda", model=None,
                                    project_root=tmp_path, logger=None, runner=fake_runner)
    assert vocals == song_dir / "vocals.wav" and instrumental.exists()
    assert [c[0][c[0].index("-d") + 1] for c in calls] == ["cuda", "cuda", "cpu"]
    assert calls[1][1]["env"]["PYTORCH_NO_CUDA_MEMORY_CACHING"] == "1"
