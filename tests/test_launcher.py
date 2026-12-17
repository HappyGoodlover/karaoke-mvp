from pathlib import Path

from launcher import build_argv, collect_argv, run_interactive


def _answers(*values):
    iterator = iter(values)

    def ask(prompt=""):
        return next(iterator)

    return ask


def _printer():
    messages = []

    def show(text=""):
        messages.append(str(text))

    return show, messages


def test_build_argv_defaults_and_optional():
    assert build_argv("Кино - Группа крови") == [
        "--song", "Кино - Группа крови", "--genre", "pop",
        "--resolution", "1080p",
    ]
    argv = build_argv("x", "rock", "ru", "720p", Path("l.txt"), Path("a.mp3"))
    assert argv == [
        "--song", "x", "--genre", "rock", "--resolution", "720p",
        "--lang", "ru", "--lyrics", "l.txt", "--audio", "a.mp3",
    ]


def test_collect_argv_defaults():
    show, _ = _printer()
    argv = collect_argv(_answers("Кино - Группа крови", "", "", "", "", ""), show)
    assert argv == [
        "--song", "Кино - Группа крови", "--genre", "pop",
        "--resolution", "1080p",
    ]


def test_collect_argv_accepts_numbers_and_values():
    show, _ = _printer()
    argv = collect_argv(
        _answers("Песня", "3", "en", "1", "", ""), show
    )
    assert argv == [
        "--song", "Песня", "--genre", "rock", "--resolution", "720p",
        "--lang", "en",
    ]
    argv2 = collect_argv(
        _answers("Песня", "metal", "ru", "720p", "", ""), show
    )
    assert argv2 == [
        "--song", "Песня", "--genre", "metal", "--resolution", "720p",
        "--lang", "ru",
    ]


def test_collect_argv_reprompts_invalid_answers():
    show, messages = _printer()
    argv = collect_argv(
        _answers("", "Песня", "jazz", "rock", "de", "ru", "4k", "1080p", "", ""),
        show,
    )
    assert argv == [
        "--song", "Песня", "--genre", "rock", "--resolution", "1080p",
        "--lang", "ru",
    ]
    assert any("пустым" in message for message in messages)
    assert any("жанр" in message.lower() for message in messages)
    assert any("язык" in message.lower() for message in messages)
    assert any("качество" in message.lower() or "разрешени" in message.lower()
               for message in messages)


def test_collect_argv_paths(tmp_path):
    lyrics = tmp_path / "my.txt"
    lyrics.write_text("Привет", encoding="utf-8")
    audio = tmp_path / "track.mp3"
    audio.write_bytes(b"x")
    missing = tmp_path / "nope.txt"

    show, _ = _printer()
    argv = collect_argv(
        _answers("Песня", "", "", "", str(missing), str(lyrics), str(audio)),
        show,
    )
    assert argv[-4:] == ["--lyrics", str(lyrics), "--audio", str(audio)]


def test_run_interactive_success_and_open():
    show, messages = _printer()
    opened = []
    code = run_interactive(
        input_fn=_answers("Кино - Группа крови", "", "", "", "", "", "д"),
        print_fn=show,
        execute_fn=lambda argv: (0, Path("output/out.mp4")),
        opener=opened.append,
    )
    assert code == 0
    assert opened == [Path("output/out.mp4")]
    assert any("Готово" in message for message in messages)


def test_run_interactive_failure_does_not_open():
    show, messages = _printer()
    opened = []
    code = run_interactive(
        input_fn=_answers("Песня", "", "", "", "", ""),
        print_fn=show,
        execute_fn=lambda argv: (1, None),
        opener=opened.append,
    )
    assert code == 1
    assert opened == []


def test_run_interactive_cancelled_on_eof():
    show, messages = _printer()
    opened = []

    def eof(prompt=""):
        raise EOFError

    code = run_interactive(
        input_fn=eof, print_fn=show,
        execute_fn=lambda argv: (0, Path("x")), opener=opened.append,
    )
    assert code == 130
    assert opened == []
    assert any("Отменено" in message for message in messages)
