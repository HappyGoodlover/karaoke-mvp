from pathlib import Path
from scripts.contract_check import validate_outputs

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
