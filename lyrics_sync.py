"""Модели и парсер LRC / Enhanced LRC для караоке-рендера."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

TIMESTAMP_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")
WORD_RE = re.compile(r"<(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?>")
LINE_RE = re.compile(r"^((?:\[\d{1,3}:\d{2}(?:\.\d{1,3})?\])+)(.*)$")

_SQUARE_TAG_RE = re.compile(r"\[[^\[\]]*\]")
_ANGLE_TAG_RE = re.compile(r"<[^<>]*>")

# Запас для последней строки, если аудио короче её старта.
LAST_LINE_FALLBACK = 5.0


@dataclass(frozen=True)
class WordTiming:
    """Старт слова в секундах и его текст."""

    start: float
    text: str


@dataclass
class LyricsLine:
    """Строка лриксы: интервал, очищенный текст и посуловые тайминги."""

    start: float
    end: float
    text: str
    words: list[WordTiming] = field(default_factory=list)


def _ts_to_seconds(minutes: str, seconds: str, frac: str | None) -> float:
    """Конвертировать компоненты таймстампа в секунды.

    Дробная часть дополняется/обрезается до 3 знаков:
    ``"5" -> 0.5``, ``"50" -> 0.50``, ``"500" -> 0.500``.
    Считаем в миллисекундах, чтобы результат точно совпадал
    с литералами вида ``10.8``.
    """
    frac_ms = int(frac.ljust(3, "0")) if frac else 0
    total_ms = int(minutes) * 60_000 + int(seconds) * 1_000 + frac_ms
    return total_ms / 1000.0


def _parse_tail(tail: str) -> tuple[str, str | None, list[WordTiming]]:
    """Разобрать хвост строки после таймстампов.

    Возвращает ``(текст строки, префикс до первого тега, слова)``.
    Префикс — ``None``, если его нет или он состоит только из пробелов;
    он становится словом со стартом строки при сборке ``LyricsLine``.
    """
    matches = list(WORD_RE.finditer(tail))
    if not matches:
        return tail.strip(), None, []

    prefix = tail[: matches[0].start()]
    prefix_out = prefix if prefix.strip() else None

    words: list[WordTiming] = []
    for i, match in enumerate(matches):
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(tail)
        chunk = tail[match.end() : stop]
        if not chunk:
            continue
        words.append(WordTiming(_ts_to_seconds(*match.groups()), chunk))

    text = (prefix or "") + "".join(word.text for word in words)
    return text.strip(), prefix_out, words


def parse_lrc(text: str, audio_duration: float) -> list[LyricsLine]:
    """Разобрать содержимое LRC-файла в отсортированные строки.

    Правила:
    - несколько таймстампов в начале дублируют текст строки;
    - метаданные (``[ti:...]`` и т.п.), пустой текст и битые
      таймстампы (секунды >= 60) пропускаются;
    - ``<mm:ss.xx>`` — посуловые тайминги (Enhanced LRC);
    - ``end`` следующей строки — старт текущей, у последней —
      ``audio_duration`` (если он не больше старта, ``start + 5``).
    """
    entries: list[tuple[float, str, list[WordTiming]]] = []

    for raw_line in text.splitlines():
        match = LINE_RE.match(raw_line.strip())
        if not match:
            continue

        starts: list[float] = []
        malformed = False
        for minutes, seconds, frac in TIMESTAMP_RE.findall(match.group(1)):
            if int(seconds) >= 60:
                malformed = True
                break
            starts.append(_ts_to_seconds(minutes, seconds, frac))
        if malformed or not starts:
            continue

        line_text, prefix, base_words = _parse_tail(match.group(2))
        if not line_text:
            continue

        for start in starts:
            words: list[WordTiming] = []
            if prefix is not None:
                words.append(WordTiming(start, prefix))
            words.extend(base_words)
            entries.append((start, line_text, words))

    entries.sort(key=lambda entry: entry[0])

    lines = [
        LyricsLine(start=start, end=0.0, text=line_text, words=words)
        for start, line_text, words in entries
    ]
    for index, line in enumerate(lines):
        if index + 1 < len(lines):
            line.end = lines[index + 1].start
        elif audio_duration > line.start:
            line.end = audio_duration
        else:
            line.end = line.start + LAST_LINE_FALLBACK
    return lines


def read_lrc(path: Path, audio_duration: float) -> list[LyricsLine]:
    """Прочитать LRC-файл (UTF-8, байты с ошибками заменяются) и разобрать."""
    return parse_lrc(path.read_text(encoding="utf-8", errors="replace"), audio_duration)


def strip_lrc_tags(text: str) -> str:
    """Оставить только текст: убрать квадратные ``[..]`` и угловые ``<..>`` теги."""
    without_angles = _ANGLE_TAG_RE.sub("", text)
    return _SQUARE_TAG_RE.sub("", without_angles).strip()
