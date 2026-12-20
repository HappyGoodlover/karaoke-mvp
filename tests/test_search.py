import logging

import pytest
import requests

from search import TrackCandidate, dedupe_candidates, search_all
from search.adapters import DEFAULT_SOURCES, build_adapters, parse_sources
from search.adapters.bandcamp import BandcampAdapter
from search.adapters.deezer import DeezerAdapter
from search.adapters.soundcloud import SoundCloudAdapter
from search.adapters.spotify import SpotifyAdapter
from search.adapters.vk import VKAdapter
from search.adapters.yandex import YandexMusicAdapter
from search.adapters.youtube import YouTubeAdapter
from search.normalize import (
    artist_similarity,
    clean_artist_name,
    clean_title,
    normalize_for_compare,
    strip_artist_prefix,
    title_similarity,
)


class FakeResponse:
    def __init__(self, data=None, status_code=200, text=""):
        self._data = data
        self.status_code = status_code
        self.text = text

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.exc:
            raise self.exc
        return self.response


class RouteSession:
    def __init__(self, post=None, get=None):
        self.post_response = post
        self.get_response = get
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.post_response

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.get_response


def _fake_ydl(entries, captured=None):
    class FakeYDL:
        def __init__(self, options):
            if captured is not None:
                captured["options"] = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, target, download=False):
            if captured is not None:
                captured["target"] = target
            return {"entries": entries}

    return FakeYDL


def test_normalize_helpers():
    assert clean_title("Кино - Группа крови (Official Video) [HD]") == "Кино - Группа крови"
    assert clean_artist_name("Кино - Topic") == "Кино"
    assert clean_artist_name("System Of A Down VEVO") == "System Of A Down"
    assert normalize_for_compare("Ёлка, LIVE!") == "елка live"
    assert strip_artist_prefix("System of a Down - Chop Suey!", "System of a Down") == "Chop Suey!"
    assert title_similarity("System of a Down - Chop Suey! (Official Video)", "Chop Suey!") == 100.0
    assert artist_similarity("System Of A Down", "system of a down") == 100.0
    assert artist_similarity("System Of A Down Tribute", "System of a Down") < 100.0


def test_parse_sources_aliases_and_errors():
    assert parse_sources("yt, sc, deezer") == ("youtube", "soundcloud", "deezer")
    assert parse_sources(None) == DEFAULT_SOURCES
    assert len(DEFAULT_SOURCES) >= 4
    with pytest.raises(ValueError):
        parse_sources("yt,unknown")


def test_build_adapters_creates_known():
    adapters = build_adapters(["yt", "deezer", "yandex"])
    assert set(adapters) == {"youtube", "deezer", "yandex"}


def test_youtube_adapter_parses_and_filters_entries():
    captured = {}
    entries = [
        {"id": "v1", "title": "System Of A Down - Chop Suey! (Official Video)",
         "duration": 210, "uploader": "System Of A Down", "live_status": "not_live",
         "webpage_url": "https://youtu.be/v1", "_type": "url"},
        {"id": "v2", "title": "live stream", "duration": 210, "uploader": "X",
         "live_status": "is_live", "webpage_url": "https://youtu.be/v2", "_type": "url"},
    ]
    adapter = YouTubeAdapter(ydl_factory=_fake_ydl(entries, captured))
    found = adapter.search("Chop Suey!", "System of a Down")
    assert len(found) == 1
    candidate = found[0]
    assert candidate.source == "youtube"
    assert candidate.download_url == "https://youtu.be/v1"
    assert candidate.duration_sec == 210.0
    assert candidate.is_official
    assert captured["target"] == "ytsearch10:System of a Down Chop Suey!"


def test_soundcloud_adapter_parses_and_scales_duration():
    entries = [{
        "id": "s1", "title": "Chop Suey", "uploader": "SOAD fan",
        "duration": 211000, "webpage_url": "https://soundcloud.com/x/chop-suey",
        "_type": "url",
    }]
    found = SoundCloudAdapter(ydl_factory=_fake_ydl(entries)).search(
        "Chop Suey!", "System of a Down"
    )
    assert len(found) == 1
    assert found[0].source == "soundcloud"
    assert found[0].duration_sec == 211.0
    assert found[0].download_url.endswith("chop-suey")


def test_deezer_adapter_parses_public_api():
    payload = {"data": [{
        "id": 859699, "title": "Chop Suey!",
        "artist": {"name": "System of a Down"},
        "duration": 210, "album": {"title": "Toxicity"},
        "link": "https://www.deezer.com/track/859699",
    }]}
    session = FakeSession(FakeResponse(payload))
    found = DeezerAdapter(session=session).search("Chop Suey!", "System of a Down")
    assert len(found) == 1
    candidate = found[0]
    assert candidate.source == "deezer"
    assert candidate.title == "Chop Suey!"
    assert candidate.artist == "System of a Down"
    assert candidate.duration_sec == 210.0
    assert candidate.is_official
    assert candidate.download_url is None
    url, kwargs = session.calls[0]
    assert url == "https://api.deezer.com/search"
    assert kwargs["params"]["q"] == "System of a Down Chop Suey!"


def test_yandex_adapter_parses_tracks_and_skips_unavailable():
    payload = {"result": {"tracks": {"results": [
        {"id": 145218627, "title": "Chop Suey!",
         "artists": [{"name": "System of a Down"}],
         "durationMs": 211140, "albums": [{"title": "Toxicity"}],
         "available": True},
        {"id": 2, "title": "Hidden", "artists": [{"name": "X"}],
         "durationMs": 1000, "available": False},
    ]}}}
    session = FakeSession(FakeResponse(payload))
    found = YandexMusicAdapter(session=session).search("Chop Suey!", "System of a Down")
    assert len(found) == 1
    candidate = found[0]
    assert candidate.source == "yandex"
    assert candidate.artist == "System of a Down"
    assert candidate.duration_sec == 211.14
    assert candidate.is_official and candidate.album == "Toxicity"
    assert candidate.url == "https://music.yandex.ru/track/145218627"


def test_spotify_adapter_skips_without_credentials(monkeypatch):
    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    adapter = SpotifyAdapter(session=FakeSession(FakeResponse({})))
    assert adapter.search("Chop Suey!", "System of a Down") == []


def test_spotify_adapter_parses_search_with_credentials():
    token_response = FakeResponse({"access_token": "tok"})
    search_response = FakeResponse({"tracks": {"items": [{
        "id": "t1", "name": "Chop Suey!",
        "artists": [{"name": "System of a Down"}],
        "duration_ms": 210000,
        "album": {"name": "Toxicity", "release_date": "2001-09-04"},
        "external_urls": {"spotify": "https://open.spotify.com/track/t1"},
    }]}})
    session = RouteSession(post=token_response, get=search_response)
    found = SpotifyAdapter(
        session=session, client_id="id", client_secret="sec"
    ).search("Chop Suey!", "System of a Down")
    assert len(found) == 1
    candidate = found[0]
    assert candidate.source == "spotify"
    assert candidate.duration_sec == 210.0
    assert candidate.year == 2001 and candidate.album == "Toxicity"
    assert candidate.download_url is None


def test_vk_adapter_requires_token(monkeypatch):
    monkeypatch.delenv("VK_TOKEN", raising=False)
    monkeypatch.delenv("VK_ACCESS_TOKEN", raising=False)
    adapter = VKAdapter(session=FakeSession(FakeResponse({})))
    assert adapter.search("Chop Suey!", "System of a Down") == []


def test_vk_adapter_parses_items():
    payload = {"response": {"items": [{
        "id": 10, "owner_id": -20, "title": "Chop Suey!",
        "artist": "System of a Down", "duration": 210,
        "url": "https://vk.com/audio.mp3",
    }]}}
    found = VKAdapter(
        session=FakeSession(FakeResponse(payload)), token="t"
    ).search("Chop Suey!", "System of a Down")
    assert len(found) == 1
    assert found[0].source == "vk"
    assert found[0].download_url == "https://vk.com/audio.mp3"
    assert found[0].url == "https://vk.com/audio-20_10"


def test_bandcamp_adapter_parses_track_links():
    page = '<a href="https://artistname.bandcamp.com/track/my-song">My Song</a>'
    found = BandcampAdapter(session=FakeSession(FakeResponse(text=page))).search(
        "My Song", "Artistname"
    )
    assert len(found) == 1
    assert found[0].source == "bandcamp"
    assert found[0].title == "My Song"
    assert found[0].download_url == "https://artistname.bandcamp.com/track/my-song"


def test_dedupe_merges_same_track_across_sources():
    youtube = TrackCandidate(
        source="youtube", title="System of a Down - Chop Suey! (Official Video)",
        artist="System of a Down", duration_sec=211.0,
        url="https://youtu.be/a", download_url="https://youtu.be/a",
        is_official=True,
    )
    deezer = TrackCandidate(
        source="deezer", title="Chop Suey!", artist="System of a Down",
        duration_sec=210.0, url="https://deezer/1", is_official=True,
        album="Toxicity",
    )
    other = TrackCandidate(
        source="deezer", title="Chop Suey!", artist="System of a Down",
        duration_sec=150.0, url="https://deezer/2", is_official=True,
    )
    merged = dedupe_candidates([youtube, deezer, other])
    assert len(merged) == 2
    group = next(item for item in merged if len(item.sources) == 2)
    assert {entry["source"] for entry in group.sources} == {"youtube", "deezer"}
    assert group.is_official
    assert group.sources[0]["download_url"] == "https://youtu.be/a"


def test_search_all_continues_when_source_fails(caplog):
    class GoodAdapter:
        def search(self, title, artist):
            return [TrackCandidate(
                source="deezer", title="Song", artist="Artist",
                duration_sec=200, url="u1", is_official=True,
            )]

    class BadAdapter:
        def search(self, title, artist):
            raise RuntimeError("boom")

    class EmptyAdapter:
        def search(self, title, artist):
            return []

    logger = logging.getLogger("karaoke-test-search")
    caplog.set_level(logging.INFO, logger="karaoke-test-search")
    found = search_all(
        "Song", "Artist", ["deezer", "youtube", "yandex", "soundcloud"], logger,
        adapters={
            "deezer": GoodAdapter(), "youtube": BadAdapter(),
            "yandex": EmptyAdapter(), "soundcloud": EmptyAdapter(),
        },
    )
    assert len(found) == 1 and found[0].source == "deezer"
    assert "boom" in caplog.text
    assert "deezer=1" in caplog.text
    assert "youtube=0" in caplog.text
