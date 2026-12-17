"""Сгенерировать логотип приложения: assets/logo.png и assets/logo.ico."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SUPERSAMPLE = 4
GRADIENT_STOPS = (0.0, 0.55, 1.0)
GRADIENT_COLORS = ((124, 58, 237), (236, 72, 153), (249, 115, 22))
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _gradient(n: int) -> np.ndarray:
    y, x = np.mgrid[0:n, 0:n].astype(np.float32)
    t = np.clip(0.55 * x / (n - 1) + 0.45 * y / (n - 1), 0.0, 1.0)
    channels = []
    for channel in range(3):
        values = [color[channel] for color in GRADIENT_COLORS]
        channels.append(np.interp(t, GRADIENT_STOPS, values))
    return np.stack(channels, axis=-1).astype(np.uint8)


def render_logo(size: int = 512) -> Image.Image:
    """Нарисовать круглый значок: градиент, микрофон и звуковые волны."""
    n = size * SUPERSAMPLE
    k = n / 512.0

    def p(value: float) -> int:
        return int(round(value * k))

    rgb = _gradient(n)
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    radius = n / 2.0 * 0.965
    mask = (xx - (n - 1) / 2.0) ** 2 + (yy - (n - 1) / 2.0) ** 2 <= radius ** 2
    alpha = np.where(mask, 255, 0).astype(np.uint8)
    base = Image.fromarray(np.dstack([rgb, alpha]))

    overlay = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    white = (255, 255, 255, 255)

    # Тонкое внутреннее кольцо.
    ring_r = 230
    draw.ellipse(
        [p(256 - ring_r), p(256 - ring_r), p(256 + ring_r), p(256 + ring_r)],
        outline=(255, 255, 255, 46), width=p(3),
    )

    # Звуковые волны справа от микрофона.
    for wave_r, wave_alpha, wave_width in ((128, 235, 15), (162, 185, 14), (196, 135, 13)):
        bbox = [p(225 - wave_r), p(200 - wave_r), p(225 + wave_r), p(200 + wave_r)]
        draw.arc(bbox, start=-48, end=48,
                 fill=(255, 255, 255, wave_alpha), width=p(wave_width))

    # Микрофон: капсула, прорези, держатель, ножка, основание.
    draw.rounded_rectangle([p(181), p(112), p(269), p(286)], radius=p(44), fill=white)
    for top in (160, 190, 220):
        draw.rounded_rectangle([p(199), p(top), p(251), p(top + 10)],
                               radius=p(5), fill=(0, 0, 0, 0))
    draw.arc([p(143), p(146), p(307), p(310)], start=0, end=180,
             fill=white, width=p(16))
    draw.rounded_rectangle([p(216), p(304), p(234), p(352)], radius=p(9), fill=white)
    draw.rounded_rectangle([p(178), p(344), p(272), p(364)], radius=p(9), fill=white)

    base.alpha_composite(overlay)
    return base.resize((size, size), Image.Resampling.LANCZOS)


def main(output_dir: Path | None = None) -> None:
    """Сохранить logo.png (512×512) и многоразмерный logo.ico."""
    target = Path(output_dir) if output_dir is not None else PROJECT_ROOT / "assets"
    target.mkdir(parents=True, exist_ok=True)
    logo = render_logo(512)
    logo.save(target / "logo.png")
    logo.save(target / "logo.ico", format="ICO", sizes=ICO_SIZES)


if __name__ == "__main__":
    main()
