"""Адаптер SoundCloud: поиск через yt-dlp ``scsearch:``."""

from __future__ import annotations

from yt_dlp import YoutubeDL

from search.adapters.youtube import _js_runtime_options
from search.models import TrackCandidate


class SoundCloudAdapter:
    """Поиск треков SoundCloud (скачивание — тем же URL через yt-dlp)."""

    name = "soundcloud"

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
            "socket_timeout": 15,
        }
        options.update(_js_runtime_options())
        with self._ydl_factory(options) as ydl:
            info = ydl.extract_info(f"scsearch{int(limit)}:{query}", download=False)
        candidates: list[TrackCandidate] = []
        for entry in (info or {}).get("entries") or []:
            if not entry:
                continue
            raw_title = str(entry.get("title") or "").strip()
            if not raw_title:
                continue
            raw_duration = entry.get("duration")
            duration = None
            if isinstance(raw_duration, (int, float)) and raw_duration > 0:
                # У SoundCloud иногда длительность приходит в миллисекундах.
                duration = float(raw_duration) / 1000.0 if raw_duration > 10000 else float(raw_duration)
            if duration is not None and not 15 <= duration <= 1800:
                continue
            url = entry.get("webpage_url") or entry.get("url") or ""
            if not url:
                continue
            uploader = str(entry.get("uploader") or entry.get("channel") or "").strip()
            bitrate = entry.get("abr")
            try:
                bitrate_value = int(round(float(bitrate))) if bitrate else None
            except (TypeError, ValueError):
                bitrate_value = None
            track_id = entry.get("id")
            candidates.append(
                TrackCandidate(
                    source=self.name,
                    title=raw_title,
                    artist=uploader or (artist or ""),
                    duration_sec=duration,
                    url=url,
                    download_url=url,
                    bitrate=bitrate_value,
                    is_official=False,
                    raw_metadata=dict(entry),
                    track_id=str(track_id) if track_id else None,
                )
            )
        return candidates
