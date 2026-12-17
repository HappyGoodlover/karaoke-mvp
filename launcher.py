"""Интерактивное меню для запуска караоке двойным кликом (Караоке.cmd)."""

from __future__ import annotations

import os
from pathlib import Path

GENRE_CHOICES = ("pop", "dance", "rock", "metal", "rap", "ballad", "chill")
LYRICS_EXTENSIONS = (".txt", ".lrc")
AUDIO_EXTENSIONS = (".mp3", ".wav", ".flac", ".m4a")

_ERROR_MESSAGES = {
    "жанр": "Не понял жанр — введите номер или название из списка.",
    "язык": "Не понял язык — введите ru, en или оставьте пустым (авто).",
    "качество": "Не понял качество — введите 1 (720p), 2 (1080p) или оставьте пустым.",
}


def build_argv(song: str, genre: str = "pop", lang: str | None = None,
               resolution: str = "1080p", lyrics_path: Path | None = None,
               audio_path: Path | None = None) -> list[str]:
    """Собрать аргументы командной строки для ``main.py`` из ответов меню."""
    argv = ["--song", song, "--genre", genre, "--resolution", resolution]
    if lang:
        argv += ["--lang", lang]
    if lyrics_path is not None:
        argv += ["--lyrics", str(lyrics_path)]
    if audio_path is not None:
        argv += ["--audio", str(audio_path)]
    return argv


def _parse_genre(answer: str) -> str:
    value = answer.strip().lower()
    if not value:
        return "pop"
    if value.isdigit():
        index = int(value)
        if 1 <= index <= len(GENRE_CHOICES):
            return GENRE_CHOICES[index - 1]
        raise ValueError("жанр")
    if value in GENRE_CHOICES:
        return value
    raise ValueError("жанр")


def _parse_lang(answer: str) -> str | None:
    value = answer.strip().lower()
    if not value or value in ("auto", "авто", "автоматически"):
        return None
    if value in ("ru", "en"):
        return value
    raise ValueError("язык")


def _parse_resolution(answer: str) -> str:
    value = answer.strip().lower()
    if not value or value in ("2", "1080", "1080p"):
        return "1080p"
    if value in ("1", "720", "720p"):
        return "720p"
    raise ValueError("качество")


def _prompt_valid(ask, prompt: str, parser, print_fn) -> object:
    while True:
        answer = ask(prompt)
        try:
            return parser(answer)
        except ValueError as exc:
            tag = str(exc)
            print_fn(_ERROR_MESSAGES.get(tag, "Не понял ответ, попробуйте ещё раз."))


def _ask_song(ask, print_fn) -> str:
    while True:
        answer = ask('Название песни (например, "Кино - Группа крови"): ').strip()
        if answer:
            return answer
        print_fn("Название не может быть пустым.")


def _ask_optional_path(ask, print_fn, prompt: str,
                       extensions: tuple[str, ...]) -> Path | None:
    while True:
        raw = ask(prompt).strip().strip('"').strip("'")
        if not raw:
            return None
        path = Path(raw).expanduser()
        if not path.is_file():
            print_fn(f"Файл не найден: {path}")
            continue
        if path.suffix.lower() not in extensions:
            print_fn("Нужен файл с расширением: " + ", ".join(extensions))
            continue
        return path


def collect_argv(input_fn=input, print_fn=print) -> list[str]:
    """Провести пользователя по вопросам и вернуть аргументы для ``main.py``."""
    print_fn("=== Караоке-MVP ===")
    print_fn("Сделаю караоке-видео: минус вокала, синхронный текст и жанровый фон.")
    print_fn("")
    song = _ask_song(input_fn, print_fn)

    print_fn("Жанр:")
    for number, name in enumerate(GENRE_CHOICES, 1):
        print_fn(f"  {number}) {name}")
    genre = _prompt_valid(input_fn, "Выберите номер или название [pop]: ",
                          _parse_genre, print_fn)

    lang = _prompt_valid(
        input_fn, "Язык текста — ru или en (Enter — определить сам): ",
        _parse_lang, print_fn,
    )

    print_fn("Качество:")
    print_fn("  1) 720p — быстрее")
    print_fn("  2) 1080p — качественнее")
    resolution = _prompt_valid(input_fn, "Выберите 1 или 2 [2]: ",
                               _parse_resolution, print_fn)

    lyrics_path = _ask_optional_path(
        input_fn, print_fn,
        "Свой текст (.txt или .lrc), Enter — найти автоматически: ",
        LYRICS_EXTENSIONS,
    )
    audio_path = _ask_optional_path(
        input_fn, print_fn,
        "Своё аудио (.mp3, .wav, .flac, .m4a), Enter — скачать с YouTube: ",
        AUDIO_EXTENSIONS,
    )
    return build_argv(song, genre, lang, resolution, lyrics_path, audio_path)


def _default_execute(argv: list[str]) -> tuple[int, Path | None]:
    from main import execute

    return execute(argv)


def _open_file(path: Path) -> None:
    opener = getattr(os, "startfile", None)
    if opener is not None:
        opener(str(path))


def run_interactive(input_fn=input, print_fn=print,
                    execute_fn=_default_execute, opener=_open_file) -> int:
    """Меню → запуск пайплайна → предложение открыть готовое видео."""
    try:
        argv = collect_argv(input_fn, print_fn)
    except (EOFError, KeyboardInterrupt):
        print_fn("")
        print_fn("Отменено.")
        return 130

    code, output = execute_fn(argv)
    if code == 0 and output is not None:
        print_fn("")
        print_fn(f"Готово: {output}")
        try:
            answer = input_fn("Открыть видео сейчас? [Д/н]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = "н"
        if answer in ("", "д", "да", "y", "yes"):
            try:
                opener(output)
            except OSError as exc:
                print_fn(f"Не удалось открыть видео: {exc}")
    return code


if __name__ == "__main__":
    raise SystemExit(run_interactive())
