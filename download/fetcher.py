"""Загрузка выбранного кандидата (напрямую или через резолв) и WAV-нормализация."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from search.models import TrackCandidate
from search.normalize import clean_artist_name, clean_title, strip_artist_prefix
from utils import DownloadError

_DOWNLOAD_HINT = "обновите yt-dlp, укажите --audio или --cookies-from-browser"


def _resolve_query(candidate: TrackCandidate) -> str | None:
    """Поисковый запрос для резолва метаданных в играбельную копию."""
    title = clean_title(candidate.title)
    if candidate.artist:
        title = strip_artist_prefix(title, candidate.artist)
    artist = clean_artist_name(candidate.artist or "")
    query = " ".join(part for part in (artist, title) if part).strip()
    return query or None


def build_download_plan(
    candidate: TrackCandidate,
) -> tuple[list[dict[str, Any]], str | None]:
    """Вернуть (варианты прямого скачивания, запрос для резолва через поиск).

    В план попадают сам кандидат (если у него есть ``download_url``) и
    играбельные альтернативы из ``candidate.sources``. Порядок: официальные
    и более качественные (по битрейту) — первыми.
    """
    raw_entries: list[dict[str, Any]] = []
    own = candidate.to_source_entry()
    if own.get("download_url"):
        raw_entries.append(own)
    for entry in candidate.sources or []:
        if entry.get("download_url") and entry.get("available", True):
            raw_entries.append(dict(entry))
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw_entries:
        marker = str(entry.get("download_url") or entry.get("url") or "")
        if not marker or marker in seen:
            continue
        seen.add(marker)
        unique.append(entry)
    unique.sort(
        key=lambda entry: (
            not bool(entry.get("is_official")),
            -(entry.get("bitrate") or 0),
            str(entry.get("source") or ""),
        )
    )
    return unique, _resolve_query(candidate)


def download_candidate(
    candidate: TrackCandidate,
    settings,
    song_dir: Path,
    logger: logging.Logger,
    *,
    resolve_fn: Callable[[str], list[dict[str, Any]]],
    download_fn: Callable[[dict[str, Any]], Path],
) -> tuple[Path, dict[str, Any]]:
    """Скачать кандидата: прямые варианты → резолв через поиск → ошибка.

    Возвращает (путь к файлу, запись источника, которая в итоге сработала).
    """
    plan, resolve_query = build_download_plan(candidate)
    errors: list[str] = []

    for entry in plan[:3]:
        url = entry.get("download_url") or entry.get("url")
        logger.info("Скачивание (%s): %s", entry.get("source"), url)
        try:
            return download_fn(entry), entry
        except DownloadError as exc:
            errors.append(exc.message)
            logger.warning(
                "Не удалось скачать «%s»: %s",
                entry.get("title") or url, exc.message,
            )

    if resolve_query:
        logger.info(
            "Нет прямой ссылки на аудио (%s) — ищу играбельную копию: %s",
            candidate.source, resolve_query,
        )
        try:
            resolved = resolve_fn(resolve_query) or []
        except DownloadError as exc:
            errors.append(exc.message)
            resolved = []
            logger.warning("Поиск играбельной копии не удался: %s", exc.message)
        for entry in resolved[:3]:
            label = entry.get("title") or entry.get("id") or entry.get("url")
            logger.info("Пробую найденную копию: %s", label)
            try:
                return download_fn(entry), entry
            except DownloadError as exc:
                errors.append(exc.message)
                logger.warning("Не удалось скачать «%s»: %s", label, exc.message)

    if errors:
        raise DownloadError("скачивание", errors[-1], hint=_DOWNLOAD_HINT)
    raise DownloadError(
        "скачивание",
        f"не удалось скачать кандидата «{candidate.artist} — {candidate.title}»",
        hint=_DOWNLOAD_HINT,
    )


def normalize_audio(
    source_path: Path,
    song_dir: Path,
    logger: logging.Logger | None = None,
) -> Path:
    """Привести аудио к WAV/PCM 44.1 кГц stereo для Demucs/Whisper.

    При отсутствии ffmpeg или ошибке конвертации возвращает исходный файл
    (пайплайн умеет работать с mp3/m4a напрямую).
    """
    source_path = Path(source_path)
    if source_path.suffix.lower() == ".wav":
        return source_path
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            import imageio_ffmpeg

            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:  # noqa: BLE001 — без ffmpeg просто оставим как есть
            ffmpeg = None
    if not ffmpeg:
        if logger is not None:
            logger.warning(
                "ffmpeg не найден — оставляю исходный формат %s", source_path.name
            )
        return source_path

    song_dir = Path(song_dir)
    target = song_dir / "source.wav"
    temp = song_dir / "source.normalized.wav"
    command = [
        str(ffmpeg), "-y", "-loglevel", "error", "-i", str(source_path),
        "-vn", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(temp),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, timeout=600)
        if not temp.is_file() or temp.stat().st_size == 0:
            raise RuntimeError("ffmpeg создал пустой файл")
        temp.replace(target)
    except Exception as exc:  # noqa: BLE001 — нормализация не должна ронять пайплайн
        temp.unlink(missing_ok=True)
        if logger is not None:
            logger.warning(
                "Не удалось нормализовать аудио в WAV (%s) — оставляю %s",
                exc, source_path.name,
            )
        return source_path
    if source_path.resolve() != target.resolve():
        source_path.unlink(missing_ok=True)
    if logger is not None:
        logger.info("Аудио нормализовано в WAV/PCM: %s", target.name)
    return target
