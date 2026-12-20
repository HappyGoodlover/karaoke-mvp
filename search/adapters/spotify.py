"""Адаптер Spotify: метаданные каталога через Web API (client credentials)."""

from __future__ import annotations

import logging
import os

import requests

from search.adapters._util import USER_AGENT, json_or_raise
from search.models import TrackCandidate

log = logging.getLogger("karaoke")


class SpotifyAdapter:
    """Поиск в Spotify; нужны SPOTIFY_CLIENT_ID и SPOTIFY_CLIENT_SECRET в .env."""

    name = "spotify"
    TOKEN_URL = "https://accounts.spotify.com/api/token"
    SEARCH_URL = "https://api.spotify.com/v1/search"

    def __init__(self, session: requests.Session | None = None,
                 client_id: str | None = None,
                 client_secret: str | None = None):
        self._session = session
        self._client_id = client_id or os.getenv("SPOTIFY_CLIENT_ID")
        self._client_secret = client_secret or os.getenv("SPOTIFY_CLIENT_SECRET")

    def search(self, title: str, artist: str | None, limit: int = 10) -> list[TrackCandidate]:
        query = " ".join(part for part in (artist, title) if part).strip()
        if not query:
            return []
        if not self._client_id or not self._client_secret:
            log.warning(
                "Spotify: источник пропущен — задайте SPOTIFY_CLIENT_ID и "
                "SPOTIFY_CLIENT_SECRET в .env"
            )
            return []
        session = self._session or requests.Session()
        token_response = session.post(
            self.TOKEN_URL,
            data={"grant_type": "client_credentials"},
            auth=(self._client_id, self._client_secret),
            headers={"User-Agent": USER_AGENT},
            timeout=10,
        )
        token_payload = json_or_raise(token_response, "Spotify token")
        access_token = token_payload.get("access_token")
        if not access_token:
            raise RuntimeError("Spotify token: пустой access_token")
        response = session.get(
            self.SEARCH_URL,
            params={"q": query, "type": "track", "limit": int(limit)},
            headers={
                "Authorization": f"Bearer {access_token}",
                "User-Agent": USER_AGENT,
                "Accept-Encoding": "identity",
            },
            timeout=10,
        )
        payload = json_or_raise(response, "Spotify")
        items = ((payload.get("tracks") or {}).get("items")) or []
        candidates: list[TrackCandidate] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            track_title = str(item.get("name") or "").strip()
            if not track_title:
                continue
            artists = ", ".join(
                str(a.get("name")).strip()
                for a in (item.get("artists") or [])
                if isinstance(a, dict) and a.get("name")
            )
            duration_ms = item.get("duration_ms")
            duration = (
                float(duration_ms) / 1000.0
                if isinstance(duration_ms, (int, float)) and duration_ms > 0
                else None
            )
            album_obj = item.get("album") or {}
            album = album_obj.get("name") if isinstance(album_obj, dict) else None
            release_date = str(album_obj.get("release_date") or "") if isinstance(album_obj, dict) else ""
            year = int(release_date[:4]) if release_date[:4].isdigit() else None
            external = item.get("external_urls") or {}
            url = str(external.get("spotify") or item.get("uri") or "")
            track_id = item.get("id")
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
                    year=year,
                    raw_metadata=dict(item),
                    track_id=str(track_id) if track_id else None,
                )
            )
        return candidates
