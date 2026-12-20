"""Адаптер VK Music (нужен токен VK_TOKEN в .env; API может быть недоступно)."""

from __future__ import annotations

import logging
import os

import requests

from search.adapters._util import USER_AGENT
from search.models import TrackCandidate

log = logging.getLogger("karaoke")


class VKAdapter:
    """Поиск аудио VK через ``audio.search`` (нужен пользовательский токен)."""

    name = "vk"
    API_URL = "https://api.vk.com/method/audio.search"

    def __init__(self, session: requests.Session | None = None,
                 token: str | None = None):
        self._session = session
        self._token = token or os.getenv("VK_TOKEN") or os.getenv("VK_ACCESS_TOKEN")

    def search(self, title: str, artist: str | None, limit: int = 10) -> list[TrackCandidate]:
        query = " ".join(part for part in (artist, title) if part).strip()
        if not query:
            return []
        if not self._token:
            log.warning("VK: источник пропущен — задайте VK_TOKEN в .env")
            return []
        session = self._session or requests.Session()
        response = session.get(
            self.API_URL,
            params={
                "q": query,
                "access_token": self._token,
                "v": "5.131",
                "count": int(limit),
            },
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
            timeout=10,
        )
        status = getattr(response, "status_code", 200)
        if status != 200:
            raise RuntimeError(f"VK: HTTP {status}")
        payload = response.json() or {}
        if payload.get("error"):
            error = payload["error"]
            raise RuntimeError(
                f"VK API error {error.get('error_code')}: {error.get('error_msg')}"
            )
        items = (payload.get("response") or {}).get("items") or []
        candidates: list[TrackCandidate] = []
        for item in items[: int(limit)]:
            if not isinstance(item, dict):
                continue
            track_title = str(item.get("title") or "").strip()
            track_artist = str(item.get("artist") or "").strip()
            if not track_title:
                continue
            raw_duration = item.get("duration")
            duration = (
                float(raw_duration)
                if isinstance(raw_duration, (int, float)) and raw_duration > 0
                else None
            )
            owner_id = item.get("owner_id")
            item_id = item.get("id")
            direct_url = item.get("url")
            url = (
                f"https://vk.com/audio{owner_id}_{item_id}"
                if owner_id is not None and item_id is not None else (direct_url or "")
            )
            candidates.append(
                TrackCandidate(
                    source=self.name,
                    title=track_title,
                    artist=track_artist,
                    duration_sec=duration,
                    url=url,
                    download_url=str(direct_url) if direct_url else None,
                    bitrate=None,
                    is_official=False,
                    raw_metadata=dict(item),
                    track_id=f"{owner_id}_{item_id}" if owner_id is not None else None,
                )
            )
        return candidates
