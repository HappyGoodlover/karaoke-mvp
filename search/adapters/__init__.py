"""Реестр адаптеров источников и разбор ``--sources``."""

from __future__ import annotations

import re

from search.adapters.bandcamp import BandcampAdapter
from search.adapters.deezer import DeezerAdapter
from search.adapters.soundcloud import SoundCloudAdapter
from search.adapters.spotify import SpotifyAdapter
from search.adapters.vk import VKAdapter
from search.adapters.yandex import YandexMusicAdapter
from search.adapters.youtube import YouTubeAdapter

SOURCE_ALIASES: dict[str, str] = {
    "yt": "youtube",
    "youtube": "youtube",
    "sc": "soundcloud",
    "soundcloud": "soundcloud",
    "deezer": "deezer",
    "ya": "yandex",
    "yandex": "yandex",
    "yandex_music": "yandex",
    "spotify": "spotify",
    "vk": "vk",
    "bandcamp": "bandcamp",
    "bc": "bandcamp",
}

DEFAULT_SOURCES: tuple[str, ...] = (
    "youtube",
    "soundcloud",
    "deezer",
    "yandex",
    "spotify",
    "vk",
    "bandcamp",
)

ADAPTER_CLASSES = {
    YouTubeAdapter.name: YouTubeAdapter,
    SoundCloudAdapter.name: SoundCloudAdapter,
    DeezerAdapter.name: DeezerAdapter,
    YandexMusicAdapter.name: YandexMusicAdapter,
    SpotifyAdapter.name: SpotifyAdapter,
    VKAdapter.name: VKAdapter,
    BandcampAdapter.name: BandcampAdapter,
}


def parse_sources(raw: str | None) -> tuple[str, ...]:
    """Разобрать ``--sources yt,soundcloud,...`` в кортеж канонических имён."""
    if raw is None or not str(raw).strip():
        return DEFAULT_SOURCES
    names: list[str] = []
    for part in re.split(r"[,;\s]+", str(raw).strip()):
        if not part:
            continue
        canonical = SOURCE_ALIASES.get(part.casefold())
        if canonical is None:
            available = ", ".join(sorted(set(SOURCE_ALIASES.values())))
            raise ValueError(
                f"неизвестный источник {part!r}; доступно: {available}"
            )
        if canonical not in names:
            names.append(canonical)
    if not names:
        raise ValueError("не указан ни один источник")
    return tuple(names)


def build_adapters(sources) -> dict[str, object]:
    """Создать адаптеры для перечисленных источников (неизвестные пропустить)."""
    adapters: dict[str, object] = {}
    for name in sources:
        canonical = SOURCE_ALIASES.get(str(name).casefold(), name)
        adapter_cls = ADAPTER_CLASSES.get(canonical)
        if adapter_cls is not None:
            adapters[canonical] = adapter_cls()
    return adapters
