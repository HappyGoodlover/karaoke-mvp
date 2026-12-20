"""Скоринг кандидатов и выбор лучшей версии трека.

Оценка — взвешенная сумма компонент 0..100 (название, исполнитель,
длительность, качество, официальность, полнота метаданных) минус штрафы
(шумные версии, недоступность скачивания). Веса настраиваемые.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from statistics import median

from search.models import METADATA_SOURCES, TrackCandidate
from search.normalize import (
    artist_similarity,
    normalize_for_compare,
    title_similarity,
)
from utils import DownloadError

# Шумные версии, которые не нужны, если пользователь не просил их в запросе.
_NOISE_PATTERNS: dict[str, re.Pattern[str]] = {
    "live": re.compile(r"\blive\b"),
    "concert": re.compile(r"\bconcert\b"),
    "festival": re.compile(r"\bfestival\b"),
    "karaoke": re.compile(r"\bkaraoke\b"),
    "cover": re.compile(r"\bcover\b"),
    "instrumental": re.compile(r"\binstrumental\b"),
    "nightcore": re.compile(r"\bnightcore\b"),
    "slowed": re.compile(r"\bslowed\b"),
    "reverb": re.compile(r"\breverb\b"),
    "8d": re.compile(r"\b8d\b"),
    "tutorial": re.compile(r"\btutorial\b"),
    "reaction": re.compile(r"\breaction\b"),
    "remix": re.compile(r"\bremix\b"),
    "tribute": re.compile(r"\btribute\b"),
    "acoustic": re.compile(r"\bacoustic\b"),
    "medley": re.compile(r"\bmedley\b"),
}


@dataclass
class RankingWeights:
    """Веса компонент скоринга (сумма основных весов = 100)."""

    title: float = 35.0
    artist: float = 20.0
    duration: float = 20.0
    quality: float = 10.0
    official: float = 10.0
    metadata: float = 5.0
    noise_penalty: float = 40.0
    unavailable_penalty: float = 1000.0
    prefer_official_bonus: float = 15.0
    duration_tolerance: float = 10.0


@dataclass
class ScoreBreakdown:
    """Разложение итоговой оценки кандидата по компонентам."""

    total: float
    title: float
    artist: float
    duration: float
    quality: float
    official: float
    metadata: float
    noise_penalty: float = 0.0
    unavailable_penalty: float = 0.0
    notes: list[str] = field(default_factory=list)

    def explain(self) -> str:
        parts = [
            f"название={self.title:.0f}",
            f"исполнитель={self.artist:.0f}",
            f"длительность={self.duration:.0f}",
            f"качество={self.quality:.0f}",
            f"официальность={self.official:.0f}",
            f"метаданные={self.metadata:.0f}",
        ]
        if self.noise_penalty:
            parts.append(f"шум=-{self.noise_penalty:.0f}")
        if self.unavailable_penalty:
            parts.append(f"недоступен=-{self.unavailable_penalty:.0f}")
        return ", ".join(parts)

    def short_reason(self) -> str:
        parts = [
            f"совпадение названия {self.title:.0f}/100",
            f"исполнителя {self.artist:.0f}/100",
            f"длительность {self.duration:.0f}/100",
        ]
        parts.extend(self.notes)
        return "; ".join(parts)


def bitrate_score(bitrate: int | None) -> float:
    """Оценка качества аудио по битрейту (kbps); неизвестно — нейтрально."""
    if bitrate is None:
        return 55.0
    if bitrate >= 320:  # включая lossless, если адаптер сообщит >=1000
        return 100.0
    if bitrate >= 256:
        return 90.0
    if bitrate >= 192:
        return 80.0
    if bitrate >= 160:
        return 65.0
    if bitrate >= 128:
        return 45.0
    return 30.0


def _is_downloadable(candidate: TrackCandidate) -> bool:
    """Можно ли получить аудио: прямая ссылка или резолв метаданных через поиск."""
    if not candidate.available:
        return False
    if candidate.download_url:
        return True
    for entry in candidate.sources or []:
        if entry.get("download_url") and entry.get("available", True):
            return True
    if candidate.source in METADATA_SOURCES and candidate.title and candidate.artist:
        return True
    return bool(candidate.url)


def noise_keywords(
    title: str,
    query_title: str,
    query_artist: str | None,
    artist: str | None = None,
) -> list[str]:
    """Найти шумные ключевые слова в названии/исполнителе, не запрошенные пользователем."""
    lowered = f"{title or ''} {artist or ''}".casefold()
    query_text = normalize_for_compare(
        f"{query_title or ''} {query_artist or ''}"
    )
    found: list[str] = []
    for keyword, pattern in _NOISE_PATTERNS.items():
        if pattern.search(lowered):
            if pattern.search(query_text):
                continue  # пользователь сам просит, например, live-версию
            found.append(keyword)
    return found


def target_duration(candidates: list[TrackCandidate]) -> float | None:
    """Эталонная длительность: медиана официальных записей, иначе всего пула."""
    official = [
        cand.duration_sec
        for cand in candidates
        if cand.duration_sec is not None and cand.duration_sec > 0 and cand.is_official
    ]
    pool = official or [
        cand.duration_sec
        for cand in candidates
        if cand.duration_sec is not None and cand.duration_sec > 0
    ]
    if not pool:
        return None
    return float(median(pool))


def duration_score(
    duration: float | None,
    target: float | None,
    tolerance: float,
) -> tuple[float, list[str]]:
    """Оценка близости к эталонной длительности + пометки об обрезке/ремиксе."""
    if duration is None or target is None or target <= 0:
        return 50.0, []
    notes: list[str] = []
    delta = abs(duration - target)
    if delta <= tolerance:
        value = max(40.0, 100.0 - 60.0 * delta / tolerance)
    else:
        value = 40.0 * max(0.0, 1.0 - (delta - tolerance) / (2.0 * tolerance))
    if duration < target * 0.80:
        value *= 0.25
        notes.append(
            f"короче эталона на {int(round(target - duration))} с — возможна обрезка"
        )
    elif duration > target * 1.30:
        value *= 0.5
        notes.append(
            f"длиннее эталона на {int(round(duration - target))} с — возможен ремикс/концерт"
        )
    return value, notes


def score_candidate(
    candidate: TrackCandidate,
    *,
    query_title: str,
    query_artist: str | None,
    target: float | None,
    weights: RankingWeights | None = None,
    prefer_official: bool = False,
) -> ScoreBreakdown:
    """Посчитать оценку одного кандидата."""
    weights = weights or RankingWeights()
    title_value = title_similarity(candidate.title, query_title)
    artist_value = artist_similarity(candidate.artist, query_artist)
    duration_value, duration_notes = duration_score(
        candidate.duration_sec, target, weights.duration_tolerance
    )
    quality_value = bitrate_score(candidate.bitrate)
    official_value = 100.0 if candidate.is_official else 0.0
    metadata_value = 100.0 if (candidate.year or candidate.album) else 0.0
    noise_hits = noise_keywords(
        candidate.title, query_title, query_artist, candidate.artist
    )
    noise_penalty = weights.noise_penalty * len(noise_hits)
    downloadable = _is_downloadable(candidate)
    unavailable_penalty = 0.0 if downloadable else weights.unavailable_penalty

    total = (
        weights.title * title_value / 100.0
        + weights.artist * artist_value / 100.0
        + weights.duration * duration_value / 100.0
        + weights.quality * quality_value / 100.0
        + weights.official * official_value / 100.0
        + weights.metadata * metadata_value / 100.0
        - noise_penalty
        - unavailable_penalty
    )
    if prefer_official and candidate.is_official:
        total += weights.prefer_official_bonus

    notes = list(duration_notes)
    if noise_hits:
        notes.append("штраф за: " + ", ".join(noise_hits))
    if candidate.is_official:
        notes.append("официальный источник")
    if not downloadable:
        notes.append("недоступен для скачивания")

    return ScoreBreakdown(
        total=round(total, 3),
        title=title_value,
        artist=artist_value,
        duration=duration_value,
        quality=quality_value,
        official=official_value,
        metadata=metadata_value,
        noise_penalty=noise_penalty,
        unavailable_penalty=unavailable_penalty,
        notes=notes,
    )


def score_candidates(
    candidates: list[TrackCandidate],
    *,
    query_title: str,
    query_artist: str | None,
    weights: RankingWeights | None = None,
    prefer_official: bool = False,
) -> list[tuple[TrackCandidate, ScoreBreakdown]]:
    """Оценить и отсортировать всех кандидатов по убыванию оценки."""
    items = list(candidates)
    weights = weights or RankingWeights()
    target = target_duration(items)
    scored = [
        (
            candidate,
            score_candidate(
                candidate,
                query_title=query_title,
                query_artist=query_artist,
                target=target,
                weights=weights,
                prefer_official=prefer_official,
            ),
        )
        for candidate in items
    ]
    scored.sort(key=lambda pair: pair[1].total, reverse=True)
    return scored


def _duration_label(duration: float | None) -> str:
    if duration is None:
        return "длительность н/д"
    minutes, seconds = divmod(int(round(duration)), 60)
    return f"{minutes}:{seconds:02d}"


def pick_best(
    candidates: list[TrackCandidate],
    *,
    query_title: str,
    query_artist: str | None = None,
    logger: logging.Logger | None = None,
    weights: RankingWeights | None = None,
    prefer_official: bool = False,
    explain: bool = False,
) -> TrackCandidate:
    """Выбрать лучшего кандидата и залогировать причины выбора.

    ``explain=True`` печатает в лог таблицу всех кандидатов с компонентами
    оценки; краткая причина выбора пишется всегда.
    """
    items = list(candidates)
    if not items:
        raise DownloadError(
            "скачивание",
            "не найдено подходящих результатов",
            hint="уточните название/исполнителя или проверьте интернет",
        )
    weights = weights or RankingWeights()
    target = target_duration(items)
    scored = score_candidates(
        items, query_title=query_title, query_artist=query_artist,
        weights=weights, prefer_official=prefer_official,
    )
    best, breakdown = scored[0]
    if logger is not None:
        if explain:
            target_label = f"{target:.0f} с" if target else "н/д"
            logger.info("Рейтинг кандидатов (эталонная длительность: %s):", target_label)
            for position, (candidate, item_score) in enumerate(scored, 1):
                logger.info(
                    "  [rank] %2d. %7.1f  %s — %s [%s] (%s): %s",
                    position, item_score.total, candidate.artist or "?",
                    candidate.title, candidate.source,
                    _duration_label(candidate.duration_sec),
                    item_score.explain(),
                )
        logger.info(
            "Выбран кандидат: %s — %s [%s, %s, оценка %.1f]: %s",
            best.artist or "?", best.title, best.source,
            _duration_label(best.duration_sec), breakdown.total,
            breakdown.short_reason(),
        )
    return best
