import pytest
import requests
from lyrics_sync import (LrclibRecord, LyricsNotFoundError, fetch_lrclib,
                         parse_lrclib_record, pick_lrclib_record,
                         record_reference_text)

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
    search_calls = [(url, kwargs) for url, kwargs in session.calls
                    if url == "https://lrclib.net/api/search"]
    assert search_calls, "должен вызываться /api/search"
    _, kwargs = search_calls[0]
    assert kwargs["params"] == {"track_name": "Группа крови", "artist_name": "Кино"}
    assert kwargs["headers"]["User-Agent"].startswith("KaraokeMVP/")

def test_fetch_without_artist_uses_q():
    session = FakeSession([])
    with pytest.raises(LyricsNotFoundError):
        fetch_lrclib("Название", None, 100, session=session)
    assert session.calls[0][1]["params"] == {"q": "Название"}


# --- Покрытие путей ошибок fetch_lrclib и parse_lrclib_record ---


class StubSession:
    """Сессия, возвращающая заранее заданный ответ и записывающая вызовы."""

    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


class ErrorResponse:
    status_code = 500

    def json(self):
        return {"message": "internal server error"}


class InvalidJsonResponse:
    status_code = 200

    def json(self):
        raise ValueError("not json")


class BrokenSession:
    """Сессия, падающая на сетевом уровне."""

    def get(self, url, **kwargs):
        raise requests.ConnectionError("connection refused")


def test_fetch_network_error_raises_lyrics_not_found(monkeypatch):
    monkeypatch.setattr("lyrics_sync.time.sleep", lambda _seconds: None)
    with pytest.raises(LyricsNotFoundError) as exc_info:
        fetch_lrclib("Группа крови", "Кино", 200, session=BrokenSession())
    assert exc_info.value.stage == "текст"


def test_fetch_non_200_raises_lyrics_not_found(monkeypatch):
    monkeypatch.setattr("lyrics_sync.time.sleep", lambda _seconds: None)
    with pytest.raises(LyricsNotFoundError) as exc_info:
        fetch_lrclib("Группа крови", "Кино", 200, session=StubSession(ErrorResponse()))
    assert "LRCLIB ответил кодом 500" in exc_info.value.message


class StatusResponse:
    def __init__(self, status_code):
        self.status_code = status_code

    def json(self):
        return {"message": "temporary"}


class JsonResponse:
    def __init__(self, status_code, data):
        self.status_code = status_code
        self._data = data

    def json(self):
        return self._data


class FlakySession:
    """Первые ошибки — исключение/статус, затем валидный ответ со списком записей."""

    def __init__(self, failures):
        self.failures = list(failures)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if url.endswith("/api/get"):
            return StatusResponse(404)
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            if isinstance(failure, int):
                return StatusResponse(failure)
            return FakeResponse(failure)
        return FakeResponse([{
            "id": 7, "trackName": "Группа крови", "artistName": "Кино",
            "duration": 200, "plainLyrics": "Текст", "syncedLyrics": "",
            "instrumental": False,
        }])


class ParamSession:
    """Отвечает по-разному на q-запрос и на запрос по track_name."""

    def __init__(self, q_behavior, track_behavior):
        self.q_behavior = q_behavior
        self.track_behavior = track_behavior
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(kwargs["params"])
        params = kwargs["params"]
        behavior = self.track_behavior if "track_name" in params else self.q_behavior
        if isinstance(behavior, Exception):
            raise behavior
        return FakeResponse(behavior)


def _valid_record():
    return {
        "id": 7, "trackName": "Группа крови", "artistName": "Кино",
        "duration": 200, "plainLyrics": "Текст", "syncedLyrics": "",
        "instrumental": False,
    }


def test_fetch_retries_after_transient_timeout(monkeypatch):
    sleeps = []
    monkeypatch.setattr("lyrics_sync.time.sleep", sleeps.append)
    session = FlakySession([requests.Timeout("read timed out")])
    result = fetch_lrclib("Группа крови", "Кино", 200, session=session)
    assert result.id == 7
    assert len(session.calls) == 3  # /api/get (404) + 2 попытки /api/search
    assert sleeps == [1.0]


def test_fetch_retries_5xx_then_succeeds(monkeypatch):
    sleeps = []
    monkeypatch.setattr("lyrics_sync.time.sleep", sleeps.append)
    session = FlakySession([503])
    result = fetch_lrclib("Группа крови", "Кино", 200, session=session)
    assert result.id == 7
    assert len(session.calls) == 3  # /api/get (404) + 2 попытки /api/search
    assert sleeps == [1.0]


def test_fetch_without_artist_falls_back_to_track_name(monkeypatch):
    monkeypatch.setattr("lyrics_sync.time.sleep", lambda _seconds: None)
    session = ParamSession([], [_valid_record()])
    result = fetch_lrclib("Группа крови", None, 200, session=session)
    assert result.id == 7
    assert session.calls == [
        {"q": "Группа крови"},
        {"track_name": "Группа крови"},
    ]


def test_fetch_without_artist_q_timeout_falls_back(monkeypatch):
    sleeps = []
    monkeypatch.setattr("lyrics_sync.time.sleep", sleeps.append)
    session = ParamSession(requests.Timeout("read timed out"), [_valid_record()])
    result = fetch_lrclib("Группа крови", None, 200, session=session)
    assert result.id == 7
    assert session.calls == [
        {"q": "Группа крови"},
        {"track_name": "Группа крови"},
    ]
    assert sleeps == []


def test_fetch_invalid_json_raises_lyrics_not_found():
    with pytest.raises(LyricsNotFoundError) as exc_info:
        fetch_lrclib(
            "Группа крови", "Кино", 200, session=StubSession(InvalidJsonResponse())
        )
    assert "LRCLIB вернул некорректный ответ" in exc_info.value.message


def test_parse_lrclib_record_maps_fields_and_defaults():
    raw = {
        "id": 42,
        "trackName": "Группа крови",
        "artistName": "Кино",
        "duration": 200,
        "plainLyrics": "Текст",
        "syncedLyrics": "[00:01.00]Текст",
        "instrumental": True,
    }
    assert parse_lrclib_record(raw) == LrclibRecord(
        42, "Группа крови", "Кино", 200.0, "Текст", "[00:01.00]Текст", True
    )

    minimal = parse_lrclib_record({"id": 7})
    assert minimal == LrclibRecord(7, "", "", None, "", "", False)


class GetSession:
    """Отвечает по-разному на лёгкий /api/get и на /api/search."""

    def __init__(self, get_response, search_response=None):
        self.get_response = get_response
        self.search_response = search_response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        outcome = (self.get_response if url.endswith("/api/get")
                   else self.search_response)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def test_fetch_prefers_light_get_endpoint():
    session = GetSession(
        JsonResponse(200, _valid_record()),
        JsonResponse(200, [{**_valid_record(), "id": 99}]),
    )
    result = fetch_lrclib("Группа крови", "Кино", 200.0, session=session)
    assert result.id == 7
    assert len(session.calls) == 1
    url, kwargs = session.calls[0]
    assert url == "https://lrclib.net/api/get"
    assert kwargs["params"] == {
        "track_name": "Группа крови",
        "artist_name": "Кино",
        "duration": 200.0,
    }


def test_fetch_falls_back_to_search_when_get_returns_404(monkeypatch):
    monkeypatch.setattr("lyrics_sync.time.sleep", lambda _seconds: None)
    session = GetSession(
        JsonResponse(404, {"message": "not found"}),
        JsonResponse(200, [_valid_record()]),
    )
    result = fetch_lrclib("Группа крови", "Кино", 200.0, session=session)
    assert result.id == 7
    assert [url.rsplit("/", 1)[-1] for url, _ in session.calls] == ["get", "search"]


def test_fetch_skips_get_when_duration_unknown():
    session = FakeSession([_valid_record()])
    result = fetch_lrclib("Группа крови", "Кино", None, session=session)
    assert result.id == 7
    assert all(url.endswith("/api/search") for url, _ in session.calls)
