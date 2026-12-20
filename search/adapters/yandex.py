"""Адаптер Яндекс.Музыки (неофициальный публичный JSON-поиск, метаданные)."""

from __future__ import annotations

import os

import requests

from search.adapters._util import USER_AGENT, json_or_raise
from search.models import TrackCandidate


class YandexMusicAdapter:
    """Поиск треков через api.music.yandex.net (токен опционален)."""

    name = "yandex"
    API_URL = "https://api.music.yandex.net/search"

    def __init__(self, session: requests.Session | None = None,
                 token: str | None = None):
        self._session = session
        self._token = token or os.getenv("YANDEX_MUSIC_TOKEN") or os.getenv("YANDEX_TOKEN")

    def search(self, title: str, artist: str | None, limit: int = 10) -> list[TrackCandidate]:
        query = " ".join(part for part in (artist, title) if part).strip()
        if not query:
            return []
        session = self._session or requests.Session()
        headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
        if self._token:
            headers["Authorization"] = f"OAuth {self._token}"
        response = session.get(
            self.API_URL,
            params={"text": query, "type": "all", "page": 0},
            headers=headers,
            timeout=10,
        )
        payload = json_or_raise(response, "Яндекс.Музыка")
        tracks = (
            ((payload.get("result") or {}).get("tracks") or {}).get("results") or []
        )
        candidates: list[TrackCandidate] = []
        for item in tracks[: int(limit)]:
            if not isinstance(item, dict):
                continue
            if item.get("available") is False:
                continue
            track_title = str(item.get("title") or "").strip()
            if not track_title:
                continue
            artists = ", ".join(
                str(a.get("name")).strip()
                for a in (item.get("artists") or [])
                if isinstance(a, dict) and a.get("name")
            )
            duration_ms = item.get("durationMs")
            duration = (
                float(duration_ms) / 1000.0
                if isinstance(duration_ms, (int, float)) and duration_ms > 0
                else None
            )
            albums = item.get("albums") or []
            album = albums[0].get("title") if albums and isinstance(albums[0], dict) else None
            track_id = item.get("id")
            url = (
                f"https://music.yandex.ru/track/{track_id}"
                if track_id is not None else ""
            )
            candidates.append(
                TrackCandidate(
                    source=self.name,
                    title=track_title,
                    artist=artists,
                    duration_sec=duration,
                    url=url,
                    download_url=None,
                    bitrate=None,
                    is_official=True,
                    album=str(album) if album else None,
                    year=None,
                    raw_metadata=dict(item),
                    track_id=str(track_id) if track_id is not None else None,
                )
            )
        return candidates
