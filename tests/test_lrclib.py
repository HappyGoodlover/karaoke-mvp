import pytest
from lyrics_sync import (LrclibRecord, LyricsNotFoundError, fetch_lrclib,
                         pick_lrclib_record, record_reference_text)

def rec(id=1, duration=200.0, title="Группа крови", artist="Кино",
        plain="Текст", synced="", instrumental=False):
    return LrclibRecord(id, title, artist, duration, plain, synced, instrumental)

def test_instrumental_and_empty_are_ignored():
    assert pick_lrclib_record([rec(1, instrumental=True)], 200, "Группа крови", "Кино") is None
    assert pick_lrclib_record([], 200, "x", None) is None

def test_close_duration_wins_over_similarity():
    close = rec(1, duration=205, title="Совсем другое", artist="X")
    far = rec(2, duration=260, title="Группа крови", artist="Кино")
    assert pick_lrclib_record([far, close], 200, "Группа крови", "Кино").id == 1

def test_duration_boundary_ten_seconds_is_accepted():
    assert pick_lrclib_record([rec(duration=210)], 200, "Группа крови", "Кино").id == 1

def test_no_duration_uses_similarity():
    a = rec(1, title="Другое", artist="X", duration=None)
    b = rec(2, title="Группа крови", artist="Кино", duration=None)
    assert pick_lrclib_record([a, b], None, "Группа крови", "Кино").id == 2

def test_reference_prefers_plain_then_synced():
    assert record_reference_text(rec(plain="Строка")) == "Строка"
    synced = "[00:01.00]Строка\n[00:02.00]Вторая"
    assert record_reference_text(rec(plain="", synced=synced)) == "Строка\nВторая"
    with pytest.raises(LyricsNotFoundError):
        record_reference_text(rec(plain="", synced=""))

class FakeResponse:
    status_code = 200
    def __init__(self, data): self._data = data
    def json(self): return self._data

class FakeSession:
    def __init__(self, data): self.data = data; self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.data)

def test_fetch_uses_track_and_artist_params():
    session = FakeSession([{"id": 7, "trackName": "Группа крови", "artistName": "Кино",
                             "duration": 200, "plainLyrics": "Текст", "syncedLyrics": "",
                             "instrumental": False}])
    result = fetch_lrclib("Группа крови", "Кино", 200, session=session)
    assert result.id == 7
    url, kwargs = session.calls[0]
    assert url == "https://lrclib.net/api/search"
    assert kwargs["params"] == {"track_name": "Группа крови", "artist_name": "Кино"}
    assert kwargs["headers"]["User-Agent"].startswith("KaraokeMVP/")

def test_fetch_without_artist_uses_q():
    session = FakeSession([])
    with pytest.raises(LyricsNotFoundError):
        fetch_lrclib("Название", None, 100, session=session)
    assert session.calls[0][1]["params"] == {"q": "Название"}
