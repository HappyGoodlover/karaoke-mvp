from config import GENRES, GENRE_STYLES, RESOLUTIONS, PROJECT_ROOT, Settings

def test_all_genres_have_style():
    assert set(GENRE_STYLES) == set(GENRES)
    for style in GENRE_STYLES.values():
        assert len(style.queries) == 3
        assert len(style.palette) == 3
        assert all(q.strip() for q in style.queries)
        assert all(c.startswith("#") and len(c) == 7 for c in style.palette)
        assert style.accent.startswith("#") and len(style.accent) == 7

def test_resolution_mapping():
    assert Settings(song="x", resolution="1080p").size == (1920, 1080)
    assert Settings(song="x", resolution="720p").size == (1280, 720)

def test_default_paths_are_under_project_root():
    s = Settings(song="x")
    assert s.cache_dir == PROJECT_ROOT / "cache"
    assert s.output_dir == PROJECT_ROOT / "output"
