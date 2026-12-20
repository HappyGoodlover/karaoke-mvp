"""Запись enhanced-LRC (с пословными таймингами) из сегментов транскрипции."""

from __future__ import annotations

from typing import Any, Sequence


def format_timestamp(seconds: float) -> str:
    """Формат ``mm:ss.xx`` (сотые доли секунды), как в enhanced-LRC."""
    total_centis = int(round(max(0.0, float(seconds)) * 100))
    minutes, remainder = divmod(total_centis, 6000)
    return f"{minutes:02d}:{remainder / 100.0:05.2f}"


def _normalize_words(segment: dict[str, Any]) -> list[dict[str, Any]]:
    words: list[dict[str, Any]] = []
    for raw in segment.get("words") or []:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("word") or raw.get("text") or "").strip()
        start = raw.get("start")
        if not text or start is None:
            continue
        words.append({"start": float(start), "text": text})
    words.sort(key=lambda item: item["start"])
    return words


def _segment_text(segment: dict[str, Any], words: list[dict[str, Any]]) -> str:
    text = str(segment.get("text") or "").strip()
    if text:
        return " ".join(text.split())
    return " ".join(word["text"] for word in words).strip()


def build_enhanced_lrc(
    segments: Sequence[dict[str, Any]],
    *,
    title: str | None = None,
    artist: str | None = None,
    language: str | None = None,
) -> str:
    """Собрать текст enhanced-LRC: ``[mm:ss.xx]<mm:ss.xx>слово ...``."""
    lines: list[dict[str, Any]] = []
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        words = _normalize_words(segment)
        text = _segment_text(segment, words)
        if not text:
            continue
        start = segment.get("start")
        if words:
            start_value = words[0]["start"]
        elif isinstance(start, (int, float)):
            start_value = float(start)
        else:
            continue
        lines.append({
            "start": max(0.0, start_value),
            "text": text,
            "words": words,
        })

    lines.sort(key=lambda item: item["start"])
    output: list[str] = []
    if title:
        output.append(f"[ti:{title}]")
    if artist:
        output.append(f"[ar:{artist}]")
    if language:
        output.append(f"[la:{language}]")
    for line in lines:
        timestamp = format_timestamp(line["start"])
        words = line["words"]
        if words:
            pieces = []
            for index, word in enumerate(words):
                tag = format_timestamp(word["start"])
                suffix = " " if index < len(words) - 1 else ""
                pieces.append(f"<{tag}>{word['text']}{suffix}")
            output.append(f"[{timestamp}]" + "".join(pieces))
        else:
            output.append(f"[{timestamp}]{line['text']}")
    return "\n".join(output) + ("\n" if output else "")
