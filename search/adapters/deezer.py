"""Адаптер Deezer: публичный Search API без авторизации (метаданные)."""

from __future__ import annotations

import requests

from search.adapters._util import USER_AGENT, json_or_raise
from search.models import TrackCandidate


class DeezerAdapter:
    """Метаданные каталога Deezer; аудио резолвится через yt-dlp при выборе."""

    name = "deezer"
    API_URL = "https://api.deezer.com/search"

    def __init__(self, session: requests.Session | None = None):
        self._session = session

    def search(self, title: str, artist: str | None, limit: int = 10) -> list[TrackCandidate]:
        query = " ".join(part for part in (artist, title) if part).strip()
        if not query:
            return []
        session = self._session or requests.Session()
        response = session.get(
            self.API_URL,
            params={"q": query, "limit": int(limit)},
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
            timeout=10,
        )
        payload = json_or_raise(response, "Deezer")
        candidates: list[TrackCandidate] = []
        for item in payload.get("data") or []:
            if not isinstance(item, dict):
                continue
            track_title = str(item.get("title") or "").strip()
            track_artist = str((item.get("artist") or {}).get("name") or "").strip()
            if not track_title:
                continue
            raw_duration = item.get("duration")
            duration = (
                float(raw_duration)
                if isinstance(raw_duration, (int, float)) and raw_duration > 0
                else None
            )
            track_id = item.get("id")
            album = (item.get("album") or {}).get("title")
            candidates.append(
                TrackCandidate(
                    source=self.name,
                    title=track_title,
                    artist=track_artist,
                    duration_sec=duration,
                    url=str(item.get("link") or ""),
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
