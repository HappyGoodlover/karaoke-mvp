"""Слой поиска и агрегации аудио-кандидатов из разных открытых источников."""

from search.models import TrackCandidate
from search.normalize import (
    clean_artist_name,
    clean_title,
    normalize_for_compare,
    title_similarity,
)
from search.aggregator import dedupe_candidates, search_all

__all__ = [
    "TrackCandidate",
    "clean_artist_name",
    "clean_title",
    "normalize_for_compare",
    "title_similarity",
    "dedupe_candidates",
    "search_all",
]
