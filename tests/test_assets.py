from pathlib import Path

from PIL import Image

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def test_logo_png_exists_and_rgba():
    path = ASSETS / "logo.png"
    assert path.is_file()
    with Image.open(path) as image:
        assert image.size == (512, 512)
        assert image.mode == "RGBA"


def test_logo_ico_has_multiple_sizes():
    path = ASSETS / "logo.ico"
    assert path.is_file()
    with Image.open(path) as image:
        sizes = image.ico.sizes()
    for size in ((16, 16), (48, 48), (256, 256)):
        assert size in sizes


def test_assets_are_not_empty():
    for name in ("logo.png", "logo.ico"):
        assert (ASSETS / name).stat().st_size > 5_000
