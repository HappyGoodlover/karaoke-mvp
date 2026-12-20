"""Нормализация названий/исполнителей для сравнения и дедупликации."""

from __future__ import annotations

import re

from rapidfuzz import fuzz

_NOISE_KEYWORDS = (
    "official video",
    "official audio",
    "official music video",
    "lyrics",
    "lyric video",
    "visualizer",
    "hd",
    "4k",
    "remaster",
    "audio",
)
_NOISE_PAREN_RE = re.compile(
    r"[\(\[\{][^\)\]\}]*(?:"
    + "|".join(re.escape(word).replace(r"\ ", r"\s+") for word in _NOISE_KEYWORDS)
    + r")[^\)\]\}]*[\)\]\}]",
    re.IGNORECASE,
)
_SPACES_RE = re.compile(r"\s+")
_TOPIC_SUFFIX = " - topic"
_ARTIST_SUFFIXES = (" - topic", "vevo", "official")


def clean_title(raw: str) -> str:
    """Убрать типовой шум из названия ролика/трека (Official Video, Lyrics и т.п.)."""
    text = str(raw or "").split("|", 1)[0]
    text = _NOISE_PAREN_RE.sub(" ", text)
    text = _SPACES_RE.sub(" ", text).strip(" -–—")
    return text or str(raw or "").strip()


def clean_artist_name(raw: str) -> str:
    """Убрать служебные суффиксы каналов (``- Topic``, ``VEVO``, ``Official``)."""
    text = _SPACES_RE.sub(" ", str(raw or "")).strip()
    changed = True
    while changed and text:
        changed = False
        lowered = text.casefold()
        for suffix in _ARTIST_SUFFIXES:
            if lowered.endswith(suffix):
                text = text[: -len(suffix)].strip(" -–—")
                changed = True
                break
    return text


def normalize_for_compare(text: str) -> str:
    """Свернуть строку для сравнения: регистр, ``ё``→``е``, пунктуация."""
    value = str(text or "").casefold().replace("ё", "е")
    value = re.sub(r"[^\w\s]", " ", value)
    return _SPACES_RE.sub(" ", value).strip()


def strip_artist_prefix(title: str, artist: str | None) -> str:
    """Срезать «Исполнитель - » в начале названия, если он там есть."""
    cleaned = clean_title(title)
    norm_title = normalize_for_compare(cleaned)
    norm_artist = normalize_for_compare(clean_artist_name(artist or ""))
    if norm_artist and norm_title.startswith(norm_artist + " "):
        # Режем по исходной строке: ищем разделитель после первых слов артиста.
        words = norm_artist.split()
        tokens = cleaned.split()
        if len(tokens) > len(words) and tokens[len(words)] in ("-", "–", "—", ":"):
            return " ".join(tokens[len(words) + 1:]).strip() or cleaned
        return " ".join(tokens[len(words):]).strip() or cleaned
    return cleaned


def title_similarity(candidate_title: str, query_title: str) -> float:
    """Сходство названия кандидата с запросом (0..100, без учёта регистра)."""
    candidate = normalize_for_compare(clean_title(candidate_title))
    wanted = normalize_for_compare(query_title)
    if not candidate or not wanted:
        return 0.0
    base = float(fuzz.token_set_ratio(candidate, wanted))
    wanted_tokens = wanted.split()
    candidate_tokens = candidate.split()
    if wanted_tokens and all(token in candidate_tokens for token in wanted_tokens):
        return 100.0
    if candidate_tokens and all(token in wanted_tokens for token in candidate_tokens):
        return max(base, 92.0)
    return max(base, 0.8 * float(fuzz.partial_ratio(candidate, wanted)))


def artist_similarity(candidate_artist: str, query_artist: str | None) -> float:
    """Сходство исполнителя с запросом (0..100); пустой запрос — нейтрально."""
    if not query_artist or not str(query_artist).strip():
        return 50.0
    candidate = normalize_for_compare(clean_artist_name(candidate_artist))
    wanted = normalize_for_compare(clean_artist_name(query_artist))
    if not candidate or not wanted:
        return 0.0
    if candidate == wanted:
        return 100.0
    candidate_tokens = candidate.split()
    wanted_tokens = wanted.split()
    if all(token in candidate_tokens for token in wanted_tokens):
        extra = [token for token in candidate_tokens if token not in set(wanted_tokens)]
        return max(60.0, 100.0 - 15.0 * len(extra))
    if all(token in wanted_tokens for token in candidate_tokens):
        return max(70.0, 100.0 - 10.0 * (len(wanted_tokens) - len(candidate_tokens)))
    return float(fuzz.token_set_ratio(candidate, wanted))
