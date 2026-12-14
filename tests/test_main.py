import pytest
from config import Settings
from main import main, parse_settings
from utils import LyricsNotFoundError

def test_defaults():
    s = parse_settings(["--song", "Кино - Группа крови"])
    assert s.song == "Кино - Группа крови"
    assert s.genre == "pop" and s.resolution == "1080p"
    assert s.whisper_model == "small" and s.device == "auto"
    assert s.fps == 30

def test_required_song():
    with pytest.raises(SystemExit) as exc:
        parse_settings([])
    assert exc.value.code == 2

def test_choices_rejected():
    with pytest.raises(SystemExit):
        parse_settings(["--song", "x", "--genre", "jazz"])

def test_error_is_printed(monkeypatch, capsys):
    def boom(settings): raise LyricsNotFoundError("текст", "не найдено", hint="--lyrics file.txt")
    monkeypatch.setattr("main.run", boom)
    code = main(["--song", "x"])
    err = capsys.readouterr().err
    assert code == 1 and "ОШИБКА [текст]" in err and "--lyrics file.txt" in err

def test_keyboard_interrupt(monkeypatch):
    monkeypatch.setattr("main.run", lambda s: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert main(["--song", "x"]) == 130
