from pathlib import Path
from types import SimpleNamespace

from config import PROJECT_ROOT
from scripts.contract_check import main, validate_outputs

def _write_ok(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    (d / "lyrics.lrc").write_text("[00:01.00]Привет\n", encoding="utf-8")
    (d / "lyrics.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nПривет\n", encoding="utf-8")
    (d / "lyrics.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (d / "lyrics.json").write_text('{"average_confidence": 0.9}', encoding="utf-8")

def test_validate_ok(tmp_path):
    _write_ok(tmp_path)
    assert validate_outputs(tmp_path) == []

def test_validate_reports_missing_and_empty(tmp_path):
    errors = validate_outputs(tmp_path)
    assert any("lyrics.lrc" in e for e in errors)
    _write_ok(tmp_path)
    (tmp_path / "lyrics.lrc").write_text("no timestamps", encoding="utf-8")
    assert any("таймин" in e for e in validate_outputs(tmp_path))
    (tmp_path / "lyrics.json").write_text("{}", encoding="utf-8")
    assert any("average_confidence" in e for e in validate_outputs(tmp_path))

def test_main_provisions_ffmpeg_before_autolrc(tmp_path, monkeypatch):
    calls = []

    def fake_ensure_ffmpeg(project_root):
        calls.append(("ffmpeg", project_root))
        return tmp_path / "ffmpeg.exe"

    def fake_run(cmd, **kwargs):
        calls.append(("autolrc", cmd))
        out = Path(cmd[cmd.index("--output") + 1])
        _write_ok(out.parent)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("scripts.contract_check.ensure_ffmpeg", fake_ensure_ffmpeg)
    monkeypatch.setattr("scripts.contract_check.subprocess.run", fake_run)
    rc = main(["--audio", "a.wav", "--lyrics", "l.txt", "--outdir", str(tmp_path / "out")])

    assert rc == 0
    assert calls[0] == ("ffmpeg", PROJECT_ROOT)
    assert calls[1][0] == "autolrc"
    cmd = calls[1][1]
    assert cmd[1:4] == ["-m", "autolrc", "align"]
