from io import BytesIO
from pathlib import Path
import pytest
from PIL import Image
from config import GENRE_STYLES, Settings
from backgrounds import (ensure_backgrounds, fit_image, generate_local_background,
                         generate_local_backgrounds, load_background_set, save_background_set)

def test_fit_image_covers_exact_size():
    img = Image.new("RGB", (800, 1200), "red")
    out = fit_image(img, (640, 360))
    assert out.size == (640, 360) and out.mode == "RGB"

def test_local_backgrounds_are_deterministic():
    a = generate_local_backgrounds("rock", (320, 180), seed=1)
    b = generate_local_backgrounds("rock", (320, 180), seed=1)
    assert len(a) == 3 and all(i.size == (320, 180) and i.mode == "RGB" for i in a)
    assert [i.tobytes() for i in a] == [i.tobytes() for i in b]
    assert generate_local_background("rock", (320, 180), 1, 0).tobytes() != \
           generate_local_background("rock", (320, 180), 1, 1).tobytes()

def test_save_and_load_roundtrip(tmp_path):
    images = generate_local_backgrounds("pop", (160, 90), 2)
    saved = save_background_set(tmp_path, images, ["A", None, "C"], ["", "", ""])
    assert [p.exists() for p in saved.paths] == [True, True, True]
    loaded = load_background_set(tmp_path)
    assert loaded is not None and loaded.credits == ["A", None, "C"]
    (tmp_path / "bg2.jpg").unlink()
    assert load_background_set(tmp_path) is None

def test_ensure_without_key_uses_local(tmp_path):
    settings = Settings(song="x", genre="rock", cache_dir=tmp_path / "cache")
    result = ensure_backgrounds(settings, logger=None)
    assert len(result.paths) == 3 and all(p.exists() for p in result.paths)
    assert result.credits == [None, None, None]

class FakeResponse:
    def __init__(self, data=None, content=b"", status=200):
        self._data, self.content, self.status_code = data, content, status
    def json(self): return self._data

class FakeSession:
    def __init__(self, photos, status=200):
        self.photos, self.status = photos, status
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if "api.unsplash.com" in url:
            return FakeResponse(self.photos, status=self.status)
        return FakeResponse(content=b"jpegbytes")

def _photo(name):
    buf = BytesIO(); Image.new("RGB", (800, 600), "blue").save(buf, format="JPEG")
    return {"urls": {"regular": f"https://img/{name}.jpg"},
            "user": {"name": f"Photographer {name}"}, "links": {"html": f"https://u/{name}"}}

def test_ensure_with_unsplash_key_saves_credits(tmp_path, monkeypatch):
    settings = Settings(song="x", genre="pop", cache_dir=tmp_path / "cache", unsplash_key="KEY")
    session = FakeSession([_photo("a"), _photo("b"), _photo("c")])
    monkeypatch.setattr("backgrounds.Image.open",
                        lambda fp: Image.new("RGB", (800, 600), "blue"))
    result = ensure_backgrounds(settings, logger=None, session=session)
    assert len(result.paths) == 3
    assert result.credits == ["Photographer a", "Photographer b", "Photographer c"]
    assert result.credit_urls[0] == "https://u/a"
    auth = session.calls[0][1]["headers"]["Authorization"]
    assert auth == "Client-ID KEY"

def test_unsplash_failure_falls_back_to_local(tmp_path):
    settings = Settings(song="x", genre="pop", cache_dir=tmp_path / "cache", unsplash_key="KEY")
    session = FakeSession([], status=500)
    result = ensure_backgrounds(settings, logger=None, session=session)
    assert len(result.paths) == 3 and result.credits == [None, None, None]
