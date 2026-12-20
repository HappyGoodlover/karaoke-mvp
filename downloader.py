"""Поиск и скачивание аудио с YouTube и описание локальных аудиотреков."""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import mutagen
from rapidfuzz import fuzz
from yt_dlp import YoutubeDL
from yt_dlp.utils import YoutubeDLError

from config import Settings

# Каноническое исключение этапа «скачивание» определено в utils;
# здесь оно реэкспортируется, тесты и main.py импортируют его из downloader.
from utils import DownloadError, KaraokeError, probe_duration

from download.fetcher import download_candidate, normalize_audio
from ranking import pick_best
from search.aggregator import search_all
from search.normalize import (
    clean_artist_name,
    clean_title as clean_search_title,
    strip_artist_prefix,
)

# Разделители «исполнитель - название»: ASCII-дефис, en dash, em dash.
_QUERY_SEPARATORS = (" - ", " – ", " — ")

# Служебные слова: скобки с ними вырезаются из заголовка целиком.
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
)

# Слова-штрафы: -40 за каждое вхождение в заголовок кандидата.
_BANNED_TITLE_WORDS = (
    "cover",
    "karaoke",
    "instrumental",
    "reaction",
    "tutorial",
    "slowed",
    "remix",
    "8d",
)

_TOPIC_SUFFIX = "- topic"
_MIN_DURATION = 60.0
_MAX_DURATION = 900.0
_LIVE_STATUSES = frozenset({"is_live", "is_upcoming"})
_VALID_ENTRY_TYPES = frozenset({"url", "video"})

_PARENS_GROUP_RE = re.compile(r"\([^()]*\)")
_SQUARE_GROUP_RE = re.compile(r"\[[^\[\]]*\]")
_HANGING_PREFIX_RE = re.compile(r"^\s*[-–—]+\s*")
_HANGING_SUFFIX_RE = re.compile(r"\s*[-–—]+\s*$")
_BANNED_TITLE_RE = re.compile(
    r"\b(?:%s)\b" % "|".join(re.escape(word) for word in _BANNED_TITLE_WORDS),
    re.IGNORECASE,
)

_DOWNLOAD_HINT = "обновите yt-dlp, укажите --audio или --cookies-from-browser"
_NO_RESULTS_HINT = "уточните запрос или передайте локальный файл через --audio"


@dataclass
class Track:
    """Источник аудио для пайплайна: локальный файл или скачанное с YouTube."""

    title: str
    artist: str | None
    duration: float | None
    source_path: Path
    video_id: str | None = None
    webpage_url: str | None = None
    source: str | None = None


def split_song_query(song: str, artist: str | None) -> tuple[str | None, str]:
    """Разделить запрос на пару «исполнитель, название».

    Явный ``artist`` имеет приоритет. Без него ищем первое вхождение
    разделителя ``" - "`` / ``" – "`` / ``" — "`` и делим по нему;
    если разделителя нет — возвращаем ``(None, song)``.
    """
    text = song.strip()
    if artist:
        return artist, text
    best: tuple[int, str] | None = None
    for separator in _QUERY_SEPARATORS:
        index = text.find(separator)
        if index >= 0 and (best is None or index < best[0]):
            best = (index, separator)
    if best is None:
        return None, text
    index, separator = best
    head = text[:index].strip()
    if not head:
        return None, text
    return head, text[index + len(separator):].strip()


def _drop_noise_group(match: re.Match[str]) -> str:
    """Заменить скобочную группу пробелом, если внутри служебные слова."""
    group = match.group(0)
    lowered = group.casefold()
    if any(keyword in lowered for keyword in _NOISE_KEYWORDS):
        return " "
    return group


def clean_title(raw: str) -> str:
    """Убрать из заголовка служебные скобки, хвост после ``|`` и висящие дефисы."""
    text = _PARENS_GROUP_RE.sub(_drop_noise_group, raw)
    text = _SQUARE_GROUP_RE.sub(_drop_noise_group, text)
    text = text.split("|", 1)[0]
    text = " ".join(text.split())
    text = _HANGING_PREFIX_RE.sub("", text)
    text = _HANGING_SUFFIX_RE.sub("", text)
    return text.strip()


def _entry_duration(entry: dict) -> float | None:
    """Длительность записи в секундах или ``None``, если она недоступна."""
    duration = entry.get("duration")
    if duration is None:
        return None
    try:
        return float(duration)
    except (TypeError, ValueError):
        return None


def _is_valid_candidate(entry: dict) -> bool:
    """Фильтры выдачи: длительность, живые трансляции, плейлисты."""
    duration = _entry_duration(entry)
    if duration is not None and not _MIN_DURATION <= duration <= _MAX_DURATION:
        return False
    if entry.get("live_status") in _LIVE_STATUSES:
        return False
    return entry.get("_type") in _VALID_ENTRY_TYPES


def _title_similarity(raw_title: str, title: str) -> float:
    """Сходство названия кандидата с искомым (без учёта регистра).

    Если все слова запроса есть в названии кандидата (например,
    «Мельница - Дороги» для «Дороги») — это точное попадание, 100:
    обычный token_set_ratio занижает такие названия из-за лишних слов.
    """
    cleaned = clean_title(raw_title).casefold()
    wanted = title.casefold().strip()
    base = float(fuzz.token_set_ratio(cleaned, wanted))
    wanted_tokens = re.findall(r"\w+", wanted)
    if wanted_tokens:
        candidate_tokens = set(re.findall(r"\w+", cleaned))
        if all(token in candidate_tokens for token in wanted_tokens):
            return 100.0
    return base


def score_candidate(
    entry: dict,
    title: str,
    artist: str | None,
    median_duration: float | None,
) -> float | None:
    """Оценить запись выдачи; ``None`` — запись отбрасывается фильтрами."""
    if not _is_valid_candidate(entry):
        return None

    raw_title = str(entry.get("title") or "")
    score = _title_similarity(raw_title, title)

    uploader = str(entry.get("uploader") or "")
    channel = str(entry.get("channel") or "")

    if artist:
        counterpart = uploader or channel
        if counterpart:
            score += 0.5 * fuzz.token_set_ratio(
                artist.casefold(), counterpart.casefold()
            )

    if (
        uploader.strip().casefold().endswith(_TOPIC_SUFFIX)
        or channel.strip().casefold().endswith(_TOPIC_SUFFIX)
    ):
        score += 25

    lowered = raw_title.casefold()
    if "official audio" in lowered:
        score += 10
    if "official video" in lowered:
        score += 5

    score -= 40 * len(_BANNED_TITLE_RE.findall(lowered))

    duration = _entry_duration(entry)
    if duration is not None and median_duration is not None:
        score -= min(abs(duration - median_duration) / 10, 20)

    return score


def rank_candidates(entries: list[dict], title: str, artist: str | None) -> list[dict]:
    """Отфильтровать и отсортировать кандидатов по убыванию оценки."""
    candidates = [entry for entry in entries if _is_valid_candidate(entry)]
    durations = [
        duration
        for duration in (_entry_duration(entry) for entry in candidates)
        if duration is not None
    ]
    median_duration = median(durations) if durations else None
    scored: list[tuple[float, int]] = []
    for position, entry in enumerate(candidates):
        score = score_candidate(entry, title, artist, median_duration)
        if score is not None:
            scored.append((score, position))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [candidates[position] for _, position in scored]


def pick_best_candidate(entries: list[dict], title: str, artist: str | None) -> dict:
    """Выбрать запись с максимальным счётом; подходящих нет — `DownloadError`."""
    ranked = rank_candidates(entries, title, artist)
    if not ranked:
        raise DownloadError(
            "скачивание",
            "не найдено подходящих результатов",
            hint=_NO_RESULTS_HINT,
        )
    return ranked[0]


def _first_tag_value(value: object) -> str | None:
    """Привести значение тега (строка или список) к непустой строке."""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _read_easy_tags(path: Path) -> tuple[str | None, str | None]:
    """Прочитать теги ``title``/``artist`` через mutagen (easy-интерфейс)."""
    try:
        audio = mutagen.File(str(path), easy=True)
    except Exception:  # noqa: BLE001 — mutagen сыплет разными типами
        return None, None
    tags = getattr(audio, "tags", None) if audio is not None else None
    if tags is None:
        return None, None
    try:
        title = _first_tag_value(tags.get("title"))
        artist = _first_tag_value(tags.get("artist"))
    except Exception:  # noqa: BLE001 — «сырые» ID3-фреймы не похожи на mapping
        return None, None
    return title, artist


def local_track(path: Path, song: str, artist: str | None, song_dir: Path) -> Track:
    """Скопировать локальный аудиофайл в кэш и описать его как `Track`.

    Приоритет названия/исполнителя (design §8.2): явные `--song`/`--artist`
    (с разбором `Артист - Название` в `song`), затем теги mutagen, затем имя
    файла через `split_song_query`; длительность — через `probe_duration`.
    """
    source = Path(path)
    if not source.is_file():
        raise KaraokeError("аудио", f"файл не найден: {source}")

    destination_dir = Path(song_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / f"source{source.suffix.lower()}"
    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)

    explicit_artist, explicit_title = split_song_query(song, artist)
    tag_title, tag_artist = _read_easy_tags(destination)
    stem_artist, stem_title = split_song_query(source.stem, None)
    title = (explicit_title or "").strip() or tag_title or stem_title
    resolved_artist = (
        (explicit_artist or "").strip()
        or tag_artist
        or stem_artist
        or None
    )

    return Track(
        title=title,
        artist=resolved_artist,
        duration=probe_duration(destination),
        source_path=destination,
    )


def _js_runtime_options() -> dict:
    """Подключить Node.js как JS-рантайм yt-dlp, если он установлен."""
    if not shutil.which("node"):
        return {}
    return {"js_runtimes": {"deno": {}, "node": {}}}


def _search_candidates(
    query: str, title: str, artist: str | None, logger: logging.Logger
) -> list[dict]:
    """Найти ``ytsearch10:<query>`` и вернуть кандидатов по убыванию оценки."""
    options = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "noplaylist": True,
        "skip_download": True,
    }
    options.update(_js_runtime_options())
    logger.info("Поиск на YouTube: %s", query)
    try:
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"ytsearch10:{query}", download=False)
    except YoutubeDLError as exc:  # DownloadError и прочие ошибки yt-dlp
        raise DownloadError("скачивание", str(exc), hint=_DOWNLOAD_HINT) from exc

    entries = [entry for entry in (info or {}).get("entries") or [] if entry]
    if not entries:
        raise DownloadError(
            "скачивание", "не найдено подходящих результатов", hint=_NO_RESULTS_HINT
        )
    ranked = rank_candidates(entries, title, artist)
    if not ranked:
        raise DownloadError(
            "скачивание", "не найдено подходящих результатов", hint=_NO_RESULTS_HINT
        )
    return ranked


def _download_options(settings: Settings, song_dir: Path) -> dict:
    """Опции yt-dlp для скачивания аудио в mp3."""
    options = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "noplaylist": True,
        "retries": 3,
        "socket_timeout": 30,
        "outtmpl": str(song_dir / "download.%(ext)s"),
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    options.update(_js_runtime_options())
    if settings.cookies_from_browser:
        options["cookiesfrombrowser"] = (settings.cookies_from_browser,)
    return options


def _download_audio(entry: dict, settings: Settings, song_dir: Path,
                    logger: logging.Logger) -> Path:
    """Скачать аудио выбранной записи в ``song_dir/source.mp3``."""
    url = entry.get("webpage_url") or entry.get("url")
    if not url and entry.get("id"):
        url = f"https://www.youtube.com/watch?v={entry['id']}"
    if not url:
        raise DownloadError(
            "скачивание", "у выбранной записи нет ссылки", hint=_DOWNLOAD_HINT
        )

    for stale in Path(song_dir).glob("download.*"):
        stale.unlink(missing_ok=True)
    options = _download_options(settings, Path(song_dir))

    logger.info("Скачивание: %s", url)
    try:
        with YoutubeDL(options) as ydl:
            ydl.download([url])
    except YoutubeDLError as exc:  # DownloadError и прочие ошибки yt-dlp
        raise DownloadError("скачивание", str(exc), hint=_DOWNLOAD_HINT) from exc

    produced = song_dir / "download.mp3"
    if not produced.exists():
        candidates = sorted(song_dir.glob("download*.mp3"))
        if not candidates:
            raise DownloadError(
                "скачивание", "yt-dlp не создал mp3-файл", hint=_DOWNLOAD_HINT
            )
        produced = candidates[0]

    destination = song_dir / "source.mp3"
    if destination.exists():
        destination.unlink()
    produced.replace(destination)
    return destination


def _artist_from_entry(entry: dict) -> str | None:
    """Имя исполнителя из записи выдачи, без суффикса ``" - Topic"``."""
    for key in ("artist", "creator", "uploader", "channel"):
        value = entry.get(key)
        if not value:
            continue
        text = str(value).strip()
        if text.casefold().endswith(_TOPIC_SUFFIX):
            text = text[: -len(_TOPIC_SUFFIX)].strip().rstrip("-–—").strip()
        if text:
            return text
    return None


def download_track(settings: Settings, song_dir: Path, logger: logging.Logger) -> Track:
    """Скачать аудио (мульти-источник) или подготовить локальный файл из `--audio`."""
    destination_dir = Path(song_dir)

    if settings.audio_path is not None:
        logger.info("Локальный аудиофайл: %s", settings.audio_path)
        return local_track(
            Path(settings.audio_path), settings.song, settings.artist, destination_dir
        )

    artist, title = split_song_query(settings.song, settings.artist)
    destination_dir.mkdir(parents=True, exist_ok=True)
    sources = tuple(getattr(settings, "sources", ("youtube",)) or ("youtube",))
    if sources == ("youtube",):
        # Обратная совместимость: только YouTube — прежний сценарий.
        return _download_track_youtube(
            settings, destination_dir, logger, artist, title
        )
    return _download_track_multi(
        settings, destination_dir, logger, artist, title, sources
    )


def _download_track_youtube(
    settings: Settings, destination_dir: Path, logger: logging.Logger,
    artist: str | None, title: str,
) -> Track:
    """Проверенный сценарий «только YouTube» (yt-dlp ytsearch + fallback)."""
    query = " ".join(filter(None, [artist, title]))
    candidates = _search_candidates(query, title, artist, logger)
    entry: dict | None = None
    source: Path | None = None
    last_error: DownloadError | None = None
    for index, candidate in enumerate(candidates[:3]):
        label = candidate.get("title") or candidate.get("id")
        if index == 0:
            logger.info("Выбрано: %s", label)
        else:
            logger.info("Пробую следующий вариант: %s", label)
        try:
            source = _download_audio(candidate, settings, destination_dir, logger)
        except DownloadError as exc:
            last_error = exc
            logger.warning("Не удалось скачать «%s»: %s", label, exc.message)
            continue
        entry = candidate
        break
    if entry is None or source is None:
        if last_error is not None:
            raise last_error
        raise DownloadError(
            "скачивание", "не удалось скачать ни один вариант", hint=_DOWNLOAD_HINT
        )

    resolved_artist = artist or _artist_from_entry(entry)
    duration = _entry_duration(entry)
    if duration is None:
        duration = probe_duration(source)

    return Track(
        title=title,
        artist=resolved_artist,
        duration=duration,
        source_path=source,
        video_id=entry.get("id"),
        webpage_url=entry.get("webpage_url") or entry.get("url"),
        source="youtube",
    )


def _download_track_multi(
    settings: Settings, destination_dir: Path, logger: logging.Logger,
    artist: str | None, title: str, sources: tuple[str, ...],
) -> Track:
    """Мульти-источник: параллельный поиск → ранжирование → загрузка."""
    candidates = search_all(title, artist, sources, logger)
    if not candidates:
        raise DownloadError(
            "скачивание", "не найдено подходящих результатов",
            hint=_NO_RESULTS_HINT,
        )
    best = pick_best(
        candidates,
        query_title=title,
        query_artist=artist,
        logger=logger,
        prefer_official=bool(getattr(settings, "prefer_official", False)),
        explain=bool(getattr(settings, "rank_explain", False)),
    )

    def resolve_fn(query: str) -> list[dict]:
        return _search_candidates(query, title, artist, logger)

    def download_fn(entry: dict) -> Path:
        ytdlp_entry = {
            "webpage_url": entry.get("download_url") or entry.get("url"),
            "url": entry.get("url"),
            "id": entry.get("track_id") or entry.get("id"),
            "title": entry.get("title"),
        }
        return _download_audio(ytdlp_entry, settings, destination_dir, logger)

    raw_source, used_entry = download_candidate(
        best, settings, destination_dir, logger,
        resolve_fn=resolve_fn, download_fn=download_fn,
    )
    source = normalize_audio(raw_source, destination_dir, logger)

    resolved_artist = (
        artist
        or clean_artist_name(best.artist or "")
        or _artist_from_entry(used_entry)
        or None
    )
    if title:
        resolved_title = title
    else:
        candidate_title = clean_search_title(best.title)
        resolved_title = (
            strip_artist_prefix(candidate_title, resolved_artist)
            or candidate_title
            or best.title
        )
    duration = (
        best.duration_sec
        or _entry_duration(used_entry)
        or probe_duration(source)
    )
    track_id = (
        used_entry.get("track_id") or used_entry.get("id") or best.track_id
    )
    return Track(
        title=resolved_title,
        artist=resolved_artist,
        duration=duration,
        source_path=source,
        video_id=str(track_id) if track_id is not None else None,
        webpage_url=used_entry.get("url") or best.url,
        source=best.source,
    )
