import logging
import wave
import pytest
from config import Settings
from downloader import (DownloadError, _download_options, clean_title,
                        download_track, local_track, pick_best_candidate,
                        rank_candidates, split_song_query)

def test_split_song_query():
    assert split_song_query("Кино - Группа крови", None) == ("Кино", "Группа крови")
    assert split_song_query("Кино – Группа крови", None) == ("Кино", "Группа крови")
    assert split_song_query("Кино — Группа крови", None) == ("Кино", "Группа крови")
    assert split_song_query("Jay-Z - 99 Problems", None) == ("Jay-Z", "99 Problems")
    assert split_song_query("Просто песня", None) == (None, "Просто песня")
    assert split_song_query("Группа крови", "Кино") == ("Кино", "Группа крови")

def test_clean_title():
    assert clean_title("Группа крови (Official Video) [HD]") == "Группа крови"
    assert clean_title("Группа крови (Lyrics)") == "Группа крови"
    assert clean_title("Кино - Группа крови | Official Audio") == "Кино - Группа крови"

def entry(title, duration=200, uploader="Someone", live_status="not_live"):
    return {"title": title, "duration": duration, "uploader": uploader,
            "channel": uploader, "live_status": live_status, "webpage_url": "https://y/1",
            "id": "1", "_type": "url"}

def test_filters_short_long_and_live():
    entries = [entry("short", 30), entry("long", 1200), entry("live", 200, live_status="is_live")]
    with pytest.raises(DownloadError):
        pick_best_candidate(entries, "Кино Группа крови", "Кино")

def test_prefers_topic_and_penalizes_cover():
    entries = [entry("Группа крови (cover)", 200, "CoverGuy"),
               entry("Группа крови", 200, "Кино - Topic")]
    assert pick_best_candidate(entries, "Группа крови", "Кино")["uploader"] == "Кино - Topic"

def test_pick_best_candidate_empty_list():
    with pytest.raises(DownloadError):
        pick_best_candidate([], "Группа крови", "Кино")

def test_prefers_right_song_over_other_song_by_same_artist():
    entries = [
        entry("Дорога сна", 193, "Мельница"),
        entry("Мельница - Дороги (Official Video)", 196, "Мельница"),
        entry("Мельница - Дороги (Ангелофрения. Аудио)", 188, "Navigator Records"),
        entry("Мельница - Дороги (LIVE @ Авторадио)", 193, "Авторадио"),
    ]
    best = pick_best_candidate(entries, "дороги", "мельница")
    assert best["title"] == "Мельница - Дороги (Official Video)"

def test_title_match_is_case_insensitive_and_allows_extra_words():
    entries = [
        entry("Дорога сна", 193, "Мельница"),
        entry("МЕЛЬНИЦА - ДОРОГИ", 193, "МЕЛЬНИЦА"),
    ]
    assert pick_best_candidate(entries, "дороги", "мельница")["title"] == "МЕЛЬНИЦА - ДОРОГИ"

def test_rank_candidates_orders_by_score_and_skips_invalid():
    entries = [
        entry("short", 20),
        entry("Дорога сна", 193, "Мельница"),
        entry("Мельница - Дороги (Official Video)", 196, "Мельница"),
    ]
    ranked = rank_candidates(entries, "дороги", "мельница")
    assert [item["title"] for item in ranked] == [
        "Мельница - Дороги (Official Video)",
        "Дорога сна",
    ]
    assert pick_best_candidate(entries, "дороги", "мельница")["title"] == ranked[0]["title"]
    assert rank_candidates([entry("short", 20)], "x", None) == []

def test_download_options_prefer_m4a_and_enable_node_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr("downloader.shutil.which",
                        lambda name: "C:/node.exe" if name == "node" else None)
    options = _download_options(Settings(song="x"), tmp_path)
    assert options["format"] == "bestaudio[ext=m4a]/bestaudio/best"
    assert "node" in options["js_runtimes"]

    monkeypatch.setattr("downloader.shutil.which", lambda name: None)
    options2 = _download_options(Settings(song="x"), tmp_path)
    assert "js_runtimes" not in options2

def test_download_track_falls_back_to_next_candidate(tmp_path, monkeypatch):
    import downloader
    first = entry("Blocked video", 200, "Channel")
    first["id"] = "bad1"; first["webpage_url"] = "https://y/bad1"
    second = entry("Good video", 200, "Channel")
    second["id"] = "good2"; second["webpage_url"] = "https://y/good2"
    monkeypatch.setattr(
        downloader, "_search_candidates",
        lambda query, title, artist, logger: [first, second],
    )
    calls = []

    def fake_download(candidate, settings, song_dir, logger):
        calls.append(candidate["id"])
        if candidate["id"] == "bad1":
            raise DownloadError("скачивание", "HTTP Error 403: Forbidden")
        out = song_dir / "source.mp3"
        out.write_bytes(b"x")
        return out

    monkeypatch.setattr(downloader, "_download_audio", fake_download)
    track = download_track(
        Settings(song="System of a Down - drugs"), tmp_path,
        logging.getLogger("karaoke"),
    )
    assert calls == ["bad1", "good2"]
    assert track.video_id == "good2"
    assert track.title == "drugs" and track.artist == "System of a Down"

def test_download_track_raises_when_all_candidates_fail(tmp_path, monkeypatch):
    import downloader
    candidates = []
    for index in range(2):
        item = entry(f"Video {index}", 200, "Channel")
        item["id"] = f"bad{index}"; item["webpage_url"] = f"https://y/bad{index}"
        candidates.append(item)
    monkeypatch.setattr(
        downloader, "_search_candidates",
        lambda query, title, artist, logger: candidates,
    )

    def always_fail(candidate, settings, song_dir, logger):
        raise DownloadError("скачивание", "HTTP Error 403: Forbidden")

    monkeypatch.setattr(downloader, "_download_audio", always_fail)
    with pytest.raises(DownloadError) as exc_info:
        download_track(Settings(song="System of a Down - drugs"), tmp_path,
                       logging.getLogger("karaoke"))
    assert "403" in exc_info.value.message

def test_local_track_reads_tags_fallback_and_duration(tmp_path):
    src = tmp_path / "Кино - Группа крови.wav"
    with wave.open(str(src), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b"\x00\x00" * 8000)
    song_dir = tmp_path / "cache"; song_dir.mkdir()
    track = local_track(src, "Кино - Группа крови", None, song_dir)
    assert track.artist == "Кино" and track.title == "Группа крови"
    assert track.source_path.exists() and 0.9 < track.duration < 1.1

def _write_wav(path):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b"\x00\x00" * 8000)

def test_local_track_explicit_song_beats_filename(tmp_path):
    src = tmp_path / "track.wav"
    _write_wav(src)
    song_dir = tmp_path / "cache1"; song_dir.mkdir()
    track = local_track(src, "Кино - Группа крови", None, song_dir)
    assert track.artist == "Кино" and track.title == "Группа крови"

def test_local_track_explicit_artist_and_title_win(tmp_path):
    src = tmp_path / "track.wav"
    _write_wav(src)
    song_dir = tmp_path / "cache2"; song_dir.mkdir()
    track = local_track(src, "Группа крови", "Кино", song_dir)
    assert track.artist == "Кино" and track.title == "Группа крови"

def test_local_track_artist_falls_back_to_filename(tmp_path):
    src = tmp_path / "Кино - Группа крови.wav"
    _write_wav(src)
    song_dir = tmp_path / "cache3"; song_dir.mkdir()
    track = local_track(src, "Группа крови", None, song_dir)
    assert track.artist == "Кино" and track.title == "Группа крови"
