"""Генерация LRC из результатов транскрипции (fallback без LRCLIB)."""

from lyrics.lrc_writer import build_enhanced_lrc, format_timestamp
from lyrics.transcribe import (
    TranscriptionResult,
    transcribe_audio,
    transcribe_with_stable_whisper,
)

__all__ = [
    "build_enhanced_lrc",
    "format_timestamp",
    "TranscriptionResult",
    "transcribe_audio",
    "transcribe_with_stable_whisper",
]
