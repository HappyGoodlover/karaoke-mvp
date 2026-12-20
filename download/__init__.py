"""Скачивание выбранного кандидата и нормализация аудио."""

from download.fetcher import (
    build_download_plan,
    download_candidate,
    normalize_audio,
)

__all__ = ["build_download_plan", "download_candidate", "normalize_audio"]
