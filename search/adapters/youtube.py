"""Адаптер YouTube: поиск через yt-dlp ``ytsearch:``."""

from __future__ import annotations

import shutil

from yt_dlp import YoutubeDL

from search.models import TrackCandidate


def _js_runtime_options() -> dict:
    if not shutil.which("node"):
        return {}
    return {"js_runtimes": {"deno": {}, "node": {}}}


class YouTubeAdapter:
    """Поиск роликов YouTube (аудио скачивается тем же URL через yt-dlp)."""

    name = "youtube"

    def __init__(self, ydl_factory=None):
        self._ydl_factory = ydl_factory or YoutubeDL

    def search(self, title: str, artist: str | None, limit: int = 10) -> list[TrackCandidate]:
        query = " ".join(part for part in (artist, title) if part).strip()
        if not query:
            return []
        options = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "noplaylist": True,
            "skip_download": True,
        }
        options.update(_js_runtime_options())
        with self._ydl_factory(options) as ydl:
            info = ydl.extract_info(f"ytsearch{int(limit)}:{query}", download=False)
        candidates: list[TrackCandidate] = []
        for entry in (info or {}).get("entries") or []:
            if not entry:
                continue
            if entry.get("_type") not in (None, "url", "video"):
                continue
            if entry.get("live_status") in ("is_live", "is_upcoming"):
                continue
            raw_duration = entry.get("duration")
            duration = (
                float(raw_duration)
                if isinstance(raw_duration, (int, float)) and raw_duration > 0
                else None
            )
            if duration is not None and not 15 <= duration <= 1800:
                continue
            raw_title = str(entry.get("title") or "").strip()
            if not raw_title:
                continue
            video_id = entry.get("id")
            url = (
                entry.get("webpage_url")
                or entry.get("url")
                or (f"https://www.youtube.com/watch?v={video_id}" if video_id else "")
            )
            if not url:
                continue
            uploader = str(entry.get("uploader") or entry.get("channel") or "").strip()
            lowered = raw_title.casefold()
            is_official = (
                uploader.casefold().endswith(" - topic")
                or "official audio" in lowered
                or "official video" in lowered
            )
            candidates.append(
                TrackCandidate(
                    source=self.name,
                    title=raw_title,
                    artist=uploader or (artist or ""),
                    duration_sec=duration,
                    url=url,
                    download_url=url,
                    bitrate=None,
                    is_official=is_official,
                    raw_metadata=dict(entry),
                    track_id=str(video_id) if video_id else None,
                )
            )
        return candidates
