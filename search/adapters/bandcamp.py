"""Адаптер Bandcamp: best-effort разбор страницы поиска (HTML)."""

from __future__ import annotations

import html
import logging
import re

import requests

from search.adapters._util import USER_AGENT
from search.models import TrackCandidate

log = logging.getLogger("karaoke")

_TRACK_LINK_RE = re.compile(
    r'<a[^>]+href="(https://[a-z0-9\-]+\.bandcamp\.com/track/[a-z0-9\-_]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


class BandcampAdapter:
    """Поиск треков Bandcamp через HTML-страницу поиска (может быть закрыта Cloudflare)."""

    name = "bandcamp"
    SEARCH_URL = "https://bandcamp.com/search"

    def __init__(self, session: requests.Session | None = None):
        self._session = session

    def search(self, title: str, artist: str | None, limit: int = 10) -> list[TrackCandidate]:
        query = " ".join(part for part in (artist, title) if part).strip()
        if not query:
            return []
        session = self._session or requests.Session()
        response = session.get(
            self.SEARCH_URL,
            params={"q": query, "item_type": "t"},
            headers={
                "User-Agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) {USER_AGENT}",
                "Accept-Language": "en-US,en;q=0.8",
            },
            timeout=12,
        )
        status = getattr(response, "status_code", 200)
        if status != 200:
            raise RuntimeError(f"Bandcamp: HTTP {status}")
        page = response.text or ""
        candidates: list[TrackCandidate] = []
        seen: set[str] = set()
        for url, inner in _TRACK_LINK_RE.findall(page):
            if url in seen:
                continue
            seen.add(url)
            track_title = html.unescape(_TAG_RE.sub(" ", inner)).strip()
            if not track_title:
                continue
            subdomain = url.split("//", 1)[1].split(".", 1)[0]
            artist_name = subdomain.replace("-", " ").strip()
            candidates.append(
                TrackCandidate(
                    source=self.name,
                    title=track_title,
                    artist=artist_name or (artist or ""),
                    duration_sec=None,
                    url=url,
                    download_url=url,
                    bitrate=None,
                    is_official=False,
                    raw_metadata={"bandcamp_url": url},
                    track_id=url.rsplit("/", 1)[-1],
                )
            )
            if len(candidates) >= int(limit):
                break
        return candidates
