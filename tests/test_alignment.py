import json
from pathlib import Path
import pytest
from lyrics_sync import (AlignmentError, KaraokeError, LyricsLine, align_lyrics,
                         align_with_fallback, build_autolrc_command,
                         is_alignment_plausible, read_alignment_report)

def test_command_includes_required_flags(tmp_path):
    cmd = build_autolrc_command(Path("vocals.wav"), Path("lyrics.txt"), Path("lyrics.lrc"),
                                title="Группа крови", artist="Кино", lang="ru",
                                model="small", device="cuda")
    for flag in ("--audio", "--lyrics", "--output", "--title", "--artist", "--lang",
                 "--model", "--device", "--enhanced-lrc", "--json-report"):
        assert flag in cmd
    assert cmd[:3] == [cmd[0], "-m", "autolrc"] and cmd[3] == "align"

def test_command_omits_artist_when_none(tmp_path):
    cmd = build_autolrc_command(Path("v.wav"), Path("l.txt"), Path("l.lrc"),
                                title="x", artist=None, lang="en", model="small", device="cpu")
    assert "--artist" not in cmd

def test_read_report(tmp_path):
    p = tmp_path / "lyrics.json"
    p.write_text(json.dumps({"average_confidence": 0.62, "resolved_line_count": 10,
                             "unresolved_line_count": 2}), encoding="utf-8")
    report = read_alignment_report(p)
    assert (report.average_confidence, report.resolved_lines, report.unresolved_lines) == (0.62, 10, 2)

def test_read_report_missing_or_broken(tmp_path):
    assert read_alignment_report(tmp_path / "nope.json") is None
    p = tmp_path / "bad.json"; p.write_text("{", encoding="utf-8")
    assert read_alignment_report(p) is None

def test_cuda_oom_retries_on_cpu(tmp_path):
    out = tmp_path / "lyrics.lrc"
    calls = []

    def fake_runner(cmd, **kwargs):
        calls.append(cmd)
        if "cuda" in cmd:
            exc = KaraokeError("выравнивание", "autolrc failed")
            exc.output = "CUDA out of memory"
            raise exc
        out.write_text("[00:01.00]Привет\n", encoding="utf-8")
        out.with_suffix(".json").write_text('{"average_confidence": 0.8}', encoding="utf-8")
        class CP: returncode = 0; stdout = ""; stderr = ""
        return CP()

    lrc, report = align_lyrics(Path("vocals.wav"), Path("lyrics.txt"), tmp_path,
                               title="x", artist=None, lang="ru", model="small",
                               device="cuda", project_root=tmp_path, logger=None,
                               runner=fake_runner)
    assert lrc.exists() and len(calls) == 2
    assert calls[0][calls[0].index("--device") + 1] == "cuda"
    assert calls[1][calls[1].index("--device") + 1] == "cpu"

def test_fallback_copies_synced_lrc(tmp_path):
    synced = tmp_path / "lyrics.synced.lrc"
    synced.write_text("[00:01.00]Привет\n", encoding="utf-8")
    def fail_runner(cmd, **kwargs):
        raise KaraokeError("выравнивание", "boom")
    lrc = align_with_fallback(Path("v.wav"), Path("l.txt"), tmp_path / "out",
                              title="x", artist=None, lang="ru", model="small",
                              device="cpu", project_root=tmp_path, synced_lrc=synced,
                              logger=None, runner=fail_runner)
    assert lrc.exists() and lrc.read_text(encoding="utf-8").startswith("[00:01.00]")

def test_no_fallback_raises_alignment_error(tmp_path):
    def fail_runner(cmd, **kwargs):
        raise KaraokeError("выравнивание", "boom")
    with pytest.raises(AlignmentError):
        align_with_fallback(Path("v.wav"), Path("l.txt"), tmp_path / "out",
                            title="x", artist=None, lang="ru", model="small",
                            device="cpu", project_root=tmp_path, synced_lrc=None,
                            logger=None, runner=fail_runner)

def test_empty_lrc_raises_alignment_error(tmp_path):
    def empty_runner(cmd, **kwargs):
        (tmp_path / "lyrics.lrc").write_text("", encoding="utf-8")
        class CP: returncode = 0; stdout = ""; stderr = ""
        return CP()

    with pytest.raises(AlignmentError):
        align_lyrics(Path("vocals.wav"), Path("lyrics.txt"), tmp_path,
                     title="x", artist=None, lang="ru", model="small",
                     device="cpu", project_root=tmp_path, logger=None,
                     runner=empty_runner)

def test_low_confidence_warns_but_succeeds(tmp_path):
    warnings = []

    class RecordingLogger:
        def warning(self, message, *args):
            warnings.append(message % args if args else message)

    def low_confidence_runner(cmd, **kwargs):
        (tmp_path / "lyrics.lrc").write_text("[00:01.00]Привет\n", encoding="utf-8")
        (tmp_path / "lyrics.json").write_text('{"average_confidence": 0.2}',
                                              encoding="utf-8")
        class CP: returncode = 0; stdout = ""; stderr = ""
        return CP()

    lrc, report = align_lyrics(Path("vocals.wav"), Path("lyrics.txt"), tmp_path,
                               title="x", artist=None, lang="ru", model="small",
                               device="cpu", project_root=tmp_path,
                               logger=RecordingLogger(), runner=low_confidence_runner)
    assert lrc.exists() and report is not None and report.average_confidence == 0.2
    assert any("Низкая уверенность" in message for message in warnings)

def test_fallback_unparseable_synced_lrc_raises(tmp_path):
    synced = tmp_path / "lyrics.synced.lrc"
    synced.write_text("[aa:bb]bad\n", encoding="utf-8")

    def fail_runner(cmd, **kwargs):
        raise KaraokeError("выравнивание", "boom")

    with pytest.raises(AlignmentError):
        align_with_fallback(Path("v.wav"), Path("l.txt"), tmp_path / "out",
                            title="x", artist=None, lang="ru", model="small",
                            device="cpu", project_root=tmp_path, synced_lrc=synced,
                            logger=None, runner=fail_runner)

def test_plausibility_flags_collapsed_lines():
    good = [LyricsLine(0.0, 2.0, "Первая строка"),
            LyricsLine(2.0, 4.0, "Вторая строка")]
    assert is_alignment_plausible(good)
    collapsed = [LyricsLine(20.44, 20.48, "Тёплое место, но улицы ждут"),
                 LyricsLine(20.48, 20.49, "Отпечатков наших ног")]
    assert not is_alignment_plausible(collapsed)
    assert not is_alignment_plausible([])

def test_collapsed_lrc_raises_alignment_error(tmp_path):
    def collapsed_runner(cmd, **kwargs):
        (tmp_path / "lyrics.lrc").write_text(
            "[00:20.44]Тёплое место, но улицы ждут\n"
            "[00:20.48]Отпечатков наших ног\n"
            "[00:20.49]Звёздная пыль на сапогах\n",
            encoding="utf-8",
        )
        class CP: returncode = 0; stdout = ""; stderr = ""
        return CP()

    with pytest.raises(AlignmentError):
        align_lyrics(Path("vocals.wav"), Path("lyrics.txt"), tmp_path,
                     title="x", artist=None, lang="ru", model="small",
                     device="cpu", project_root=tmp_path, logger=None,
                     runner=collapsed_runner)

def test_fallback_audio_retries_on_full_mix(tmp_path):
    primary = tmp_path / "vocals.wav"; primary.write_bytes(b"x")
    mix = tmp_path / "source.mp3"; mix.write_bytes(b"x")
    out = tmp_path / "lyrics.lrc"

    def mixed_runner(cmd, **kwargs):
        audio = cmd[cmd.index("--audio") + 1]
        if audio == str(primary):
            out.write_text(
                "[00:20.44]Тёплое место, но улицы ждут\n"
                "[00:20.48]Отпечатков наших ног\n",
                encoding="utf-8",
            )
        else:
            out.write_text(
                "[00:44.52]Тёплое место, но улицы ждут\n"
                "[00:48.68]Отпечатков наших ног\n"
                "[01:10.10]Солнечный день в ослепительных снах\n",
                encoding="utf-8",
            )
        class CP: returncode = 0; stdout = ""; stderr = ""
        return CP()

    lrc = align_with_fallback(primary, Path("lyrics.txt"), tmp_path,
                              title="x", artist=None, lang="ru", model="small",
                              device="cpu", project_root=tmp_path, synced_lrc=None,
                              logger=None, runner=mixed_runner, fallback_audio=mix)
    assert lrc == out
    assert out.read_text(encoding="utf-8").startswith("[00:44.52]")
