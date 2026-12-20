"""Модель кандидата трека, общая для всех источников."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Источники, которые можно скачать напрямую через yt-dlp (есть download_url).
DIRECT_SOURCES = frozenset({"youtube", "soundcloud", "vk", "bandcamp"})
# Метаданные каталогов: сами не отдают полный аудиопоток, но дают точные
# название/исполнителя/длительность/альбом; при выборе резолвятся в играбельную
# копию через yt-dlp.
METADATA_SOURCES = frozenset({"deezer", "spotify", "yandex"})


@dataclass
class TrackCandidate:
    """Один найденный трек (или объединённая группа одинаковых треков)."""

    source: str
    title: str
    artist: str
    duration_sec: float | None
    url: str
    download_url: str | None = None
    bitrate: int | None = None
    is_official: bool = False
    album: str | None = None
    year: int | None = None
    raw_metadata: dict[str, Any] = field(default_factory=dict)
    track_id: str | None = None
    available: bool = True
    # Альтернативные варианты того же трека из других источников (после
    # дедупликации). Каждый элемент — словарь вида to_source_entry().
    sources: list[dict[str, Any]] = field(default_factory=list)

    def to_source_entry(self) -> dict[str, Any]:
        """Краткое описание варианта для списка ``sources`` / загрузчика."""
        return {
            "source": self.source,
            "track_id": self.track_id,
            "title": self.title,
            "artist": self.artist,
            "duration_sec": self.duration_sec,
            "url": self.url,
            "download_url": self.download_url,
            "bitrate": self.bitrate,
            "is_official": self.is_official,
            "album": self.album,
            "year": self.year,
            "available": self.available,
        }
