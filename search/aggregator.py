"""Параллельный поиск по источникам и дедупликация кандидатов."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from search.adapters import build_adapters
from search.models import TrackCandidate
from search.normalize import (
    clean_artist_name,
    normalize_for_compare,
    strip_artist_prefix,
)

DEDUPE_DURATION_TOLERANCE = 3.0


def dedupe_candidates(
    candidates: list[TrackCandidate],
    tolerance: float = DEDUPE_DURATION_TOLERANCE,
) -> list[TrackCandidate]:
    """Схлопнуть одинаковые треки из разных источников в одного кандидата.

    Одинаковыми считаются треки с совпадающими нормализованными
    (исполнитель, название) и длительностью в пределах ``±tolerance`` секунд
    (неизвестная длительность не мешает объединению). Все варианты
    сохраняются в ``sources`` канонического кандидата.
    """
    groups: list[list[TrackCandidate]] = []
    group_keys: list[tuple[str, str]] = []
    for candidate in candidates:
        artist_key = normalize_for_compare(clean_artist_name(candidate.artist))
        title_key = normalize_for_compare(
            strip_artist_prefix(candidate.title, candidate.artist)
        )
        placed = False
        for group, key in zip(groups, group_keys):
            if key != (artist_key, title_key):
                continue
            if any(_durations_close(member.duration_sec, candidate.duration_sec, tolerance)
                   for member in group):
                group.append(candidate)
                placed = True
                break
        if not placed:
            groups.append([candidate])
            group_keys.append((artist_key, title_key))
    return [_merge_group(group) for group in groups]


def _durations_close(a: float | None, b: float | None, tolerance: float) -> bool:
    if a is None or b is None:
        return True
    return abs(a - b) <= tolerance


def _representative_key(candidate: TrackCandidate) -> tuple:
    return (
        1 if candidate.is_official else 0,
        1 if candidate.album else 0,
        1 if candidate.year else 0,
        candidate.bitrate or 0,
        1 if candidate.download_url else 0,
    )


def _merge_group(group: list[TrackCandidate]) -> TrackCandidate:
    """Выбрать канонического представителя и собрать ``sources``."""
    ordered = sorted(
        group,
        key=lambda item: (_representative_key(item), item.source),
        reverse=True,
    )
    # reversed источник для стабильности: предпочитаем более "каталожные" источники.
    representative = ordered[0]
    entries: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for member in group:
        entry = member.to_source_entry()
        marker = f"{entry.get('source')}|{entry.get('url')}"
        if marker in seen_urls:
            continue
        seen_urls.add(marker)
        entries.append(entry)
    # Сначала играбельные варианты (есть download_url), затем метаданные.
    entries.sort(key=lambda entry: 0 if entry.get("download_url") else 1)
    bitrates = [member.bitrate for member in group if member.bitrate]
    known_duration = next(
        (rep.duration_sec for rep in ordered if rep.duration_sec is not None),
        representative.duration_sec,
    )
    album = next((rep.album for rep in ordered if rep.album), representative.album)
    year = next((rep.year for rep in ordered if rep.year), representative.year)
    return TrackCandidate(
        source=representative.source,
        title=representative.title,
        artist=representative.artist,
        duration_sec=known_duration,
        url=representative.url,
        download_url=representative.download_url,
        bitrate=max(bitrates) if bitrates else representative.bitrate,
        is_official=any(member.is_official for member in group),
        album=album,
        year=year,
        raw_metadata=dict(representative.raw_metadata),
        track_id=representative.track_id,
        available=any(member.available for member in group),
        sources=entries,
    )


def search_all(
    title: str,
    artist: str | None,
    sources,
    logger: logging.Logger,
    *,
    adapters: dict[str, Any] | None = None,
    max_workers: int | None = None,
) -> list[TrackCandidate]:
    """Опросить все источники параллельно; ошибка источника не роняет поиск."""
    source_names = [str(name) for name in sources]
    logger.info("Поиск по источникам (%d): %s", len(source_names), ", ".join(source_names))
    adapter_map = adapters if adapters is not None else build_adapters(source_names)

    raw: list[TrackCandidate] = []
    stats: dict[str, int] = {}
    errors: dict[str, str] = {}

    to_run = [name for name in source_names if name in adapter_map]
    for name in source_names:
        if name not in adapter_map:
            errors[name] = "адаптер не найден"
            logger.warning("Источник %s: адаптер не найден — пропускаю", name)

    workers = max_workers or max(1, len(to_run))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(adapter_map[name].search, title, artist): name
            for name in to_run
        }
        for future in as_completed(futures):
            name = futures[future]
            try:
                found = future.result() or []
            except Exception as exc:  # noqa: BLE001 — сбой источника не критичен
                errors[name] = str(exc)
                logger.warning("Источник %s: ошибка поиска (%s) — пропускаю", name, exc)
                found = []
            stats[name] = len(found)
            raw.extend(found)

    summary = ", ".join(f"{name}={stats.get(name, 0)}" for name in source_names)
    logger.info("Результаты поиска: %s", summary)
    if errors:
        logger.info(
            "Источники с ошибками: %s",
            "; ".join(f"{name}: {message}" for name, message in errors.items()),
        )
    if not raw:
        return []
    deduped = dedupe_candidates(raw)
    logger.info("Кандидатов всего: %d, после дедупликации: %d", len(raw), len(deduped))
    return deduped
