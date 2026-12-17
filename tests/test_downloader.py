import wave
import pytest
from downloader import (DownloadError, clean_title, local_track,
                        pick_best_candidate, split_song_query)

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
