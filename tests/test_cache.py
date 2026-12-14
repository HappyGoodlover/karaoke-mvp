import pytest
from config import Settings
from cache import align_key, render_key, reset_stage, resolve_output_path, song_cache_dir

def files(tmp_path):
    a = tmp_path / "lyrics.txt"; a.write_text("текст", encoding="utf-8")
    b = tmp_path / "vocals.wav"; b.write_bytes(b"RIFF1")
    return a, b

def test_align_key_depends_on_content(tmp_path):
    lyr, voc = files(tmp_path)
    k = align_key("ru", "small", "cuda", True, lyr, voc)
    assert len(k) == 16 and k == align_key("ru", "small", "cuda", True, lyr, voc)
    voc.write_bytes(b"RIFF2")
    assert align_key("ru", "small", "cuda", True, lyr, voc) != k
    assert align_key("ru", "medium", "cuda", True, lyr, voc) != k

def test_render_key_depends_on_inputs(tmp_path):
    lrc = tmp_path / "lyrics.lrc"; lrc.write_text("[00:01.00]x", encoding="utf-8")
    inst = tmp_path / "instrumental.wav"; inst.write_bytes(b"RIFF")
    bg = tmp_path / "bg.jpg"; bg.write_bytes(b"jpg")
    base = render_key("rock", "1080p", 30, lrc, inst, [bg], "Кино", "Группа крови")
    assert len(base) == 16
    assert render_key("pop", "1080p", 30, lrc, inst, [bg], "Кино", "Группа крови") != base
    assert render_key("rock", "720p", 30, lrc, inst, [bg], "Кино", "Группа крови") != base
    bg.write_bytes(b"jpg2")
    assert render_key("rock", "1080p", 30, lrc, inst, [bg], "Кино", "Группа крови") != base

def test_song_cache_dir_uses_slug_and_hash(tmp_path):
    s = Settings(song="Кино - Группа крови", cache_dir=tmp_path)
    d = song_cache_dir(s)
    assert d.parent == tmp_path and d.name.startswith("kino-gruppa-krovi__") and len(d.name.rsplit("__", 1)[1]) == 8

def test_reset_stage_separate_cascades(tmp_path):
    s = Settings(song="x", cache_dir=tmp_path / "cache")
    d = song_cache_dir(s); d.mkdir(parents=True)
    for name in ("source.mp3", "lyrics.txt", "vocals.wav", "instrumental.wav",
                 "lyrics.lrc", "lyrics.json", "render.json"):
        (d / name).write_bytes(b"x")
    reset_stage(s, "separate")
    assert (d / "source.mp3").exists() and (d / "lyrics.txt").exists()
    for name in ("vocals.wav", "instrumental.wav", "lyrics.lrc", "lyrics.json", "render.json"):
        assert not (d / name).exists()

def test_reset_stage_download_removes_song_dir(tmp_path):
    s = Settings(song="x", cache_dir=tmp_path / "cache")
    d = song_cache_dir(s); d.mkdir(parents=True); (d / "source.mp3").write_bytes(b"x")
    reset_stage(s, "download")
    assert not d.exists()

def test_reset_backgrounds_and_render(tmp_path):
    s = Settings(song="x", genre="rock", cache_dir=tmp_path / "cache")
    bgs = s.cache_dir / "backgrounds" / "rock"; bgs.mkdir(parents=True)
    (bgs / "bg1.jpg").write_bytes(b"x")
    d = song_cache_dir(s); d.mkdir(parents=True); (d / "render.json").write_bytes(b"{}")
    reset_stage(s, "backgrounds")
    assert not bgs.exists() and not (d / "render.json").exists()

def test_resolve_output_path_collisions(tmp_path):
    s = Settings(song="x", output_dir=tmp_path)
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_karaoke.mp4"
    (tmp_path / "song_karaoke.mp4").write_bytes(b"x")
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_rock_karaoke.mp4"
    (tmp_path / "song_rock_karaoke.mp4").write_bytes(b"x")
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_rock_1080p_karaoke.mp4"
    (tmp_path / "song_rock_1080p_karaoke.mp4").write_bytes(b"x")
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_rock_1080p_2_karaoke.mp4"
    explicit = tmp_path / "explicit.mp4"
    s.output_path = explicit
    assert resolve_output_path(s, "song", "rock", "1080p") == explicit
