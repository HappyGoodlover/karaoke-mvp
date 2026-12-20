"""Fallback-транскрипция вокала (Whisper через stable-ts) с пословными таймингами.

Используется, когда LRCLIB не нашёл текст песни. Модель — stable-ts
(``stable_whisper``, уже входит в зависимости autolrc-tools): она даёт
word-level тайминги, из которых мы собираем enhanced-LRC. WhisperX не
обязателен; если он понадобится, сюда можно добавить второй бэкенд.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config import PROJECT_ROOT
from lyrics.lrc_writer import build_enhanced_lrc
from utils import AlignmentError

log = logging.getLogger("karaoke")
STAGE = "выравнивание"


@dataclass
class TranscriptionResult:
    """Результат распознавания: текст, enhanced-LRC, язык, сегменты."""

    text: str
    lrc: str
    language: str | None = None
    segments: list[dict[str, Any]] = field(default_factory=list)


def segments_from_stable_result(result: Any) -> list[dict[str, Any]]:
    """Преобразовать результат stable-ts в список сегментов-словарей."""
    segments: list[dict[str, Any]] = []
    for segment in getattr(result, "segments", None) or []:
        words: list[dict[str, Any]] = []
        for word in getattr(segment, "words", None) or []:
            text = str(getattr(word, "word", "") or "").strip()
            start = getattr(word, "start", None)
            end = getattr(word, "end", None)
            if not text or start is None:
                continue
            words.append({
                "start": float(start),
                "end": float(end) if end is not None else None,
                "word": text,
            })
        seg_start = getattr(segment, "start", None)
        seg_end = getattr(segment, "end", None)
        segments.append({
            "start": float(seg_start) if seg_start is not None else (
                words[0]["start"] if words else None
            ),
            "end": float(seg_end) if seg_end is not None else None,
            "text": str(getattr(segment, "text", "") or "").strip(),
            "words": words,
        })
    return segments


def transcription_text(segments: list[dict[str, Any]]) -> str:
    """Чистый текст транскрипции (по строкам, без пустых)."""
    lines: list[str] = []
    for segment in segments:
        text = " ".join(str(segment.get("text") or "").split()).strip()
        if not text and segment.get("words"):
            text = " ".join(
                str(word.get("word") or "").strip()
                for word in segment["words"]
                if word.get("word")
            ).strip()
        if text:
            lines.append(text)
    return "\n".join(lines)


def transcribe_with_stable_whisper(
    audio_path: Path,
    *,
    model_name: str = "small",
    device: str = "cuda",
    language: str | None = None,
    title: str | None = None,
    artist: str | None = None,
    model: Any = None,
) -> TranscriptionResult:
    """Распознать вокал (Whisper) и вернуть текст + enhanced-LRC."""
    if model is None:
        import stable_whisper  # тяжёлый импорт — только по необходимости

        log.info("Загружаю модель Whisper (%s, %s)...", model_name, device)
        model = stable_whisper.load_model(model_name, device=device)
    kwargs: dict[str, Any] = {"word_timestamps": True, "verbose": None}
    if language:
        kwargs["language"] = language
    result = model.transcribe(str(audio_path), **kwargs)
    segments = segments_from_stable_result(result)
    text = transcription_text(segments)
    if not text.strip():
        raise AlignmentError(
            STAGE,
            "Whisper не распознал текст в вокале",
            hint="указажите свой текст: --lyrics файл.txt или «Свои материалы» в приложении",
        )
    detected = getattr(result, "language", None) or language
    lrc = build_enhanced_lrc(
        segments, title=title, artist=artist, language=detected
    )
    return TranscriptionResult(
        text=text, lrc=lrc, language=detected, segments=segments
    )


def _ensure_ffmpeg_available() -> None:
    """stable-ts читает аудио через ffmpeg; подставим shim, если его нет в PATH."""
    if shutil.which("ffmpeg"):
        return
    try:
        from utils import ensure_ffmpeg

        ensure_ffmpeg(PROJECT_ROOT)
    except Exception:  # noqa: BLE001 — ошибка всё равно всплывёт понятным AlignmentError
        pass


def transcribe_audio(
    audio_path: Path,
    *,
    model_name: str = "small",
    device: str = "cuda",
    language: str | None = None,
    title: str | None = None,
    artist: str | None = None,
    model: Any = None,
) -> TranscriptionResult:
    """Безопасная обёртка: любые сбои превращаются в `AlignmentError`."""
    try:
        _ensure_ffmpeg_available()
        return transcribe_with_stable_whisper(
            audio_path, model_name=model_name, device=device,
            language=language, title=title, artist=artist, model=model,
        )
    except AlignmentError:
        raise
    except Exception as exc:  # noqa: BLE001 — понятная ошибка вместо трейсбека
        raise AlignmentError(
            STAGE,
            f"не удалось распознать текст по вокалу: {exc}",
            hint=(
                "указажите свой текст (--lyrics файл.txt / «Свои материалы»), "
                "попробуйте --whisper-model small или --device cpu"
            ),
        ) from exc
