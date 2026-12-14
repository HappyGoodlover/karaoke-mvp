from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from lyrics_sync import LyricsLine, WordTiming
from video_builder import (BackgroundAnimator, build_overlay, find_line_index,
                           load_font, render_frame, wrap_text, VideoSpec)

LINES = [
    LyricsLine(1.0, 3.0, "Первая строка", [WordTiming(1.0, "Первая "), WordTiming(1.8, "строка")]),
    LyricsLine(3.0, 5.0, "Вторая строка", []),
]

def test_find_line_index():
    assert find_line_index(LINES, 0.5) == -1
    assert find_line_index(LINES, 1.0) == 0
    assert find_line_index(LINES, 2.9) == 0
    assert find_line_index(LINES, 3.0) == 1
    assert find_line_index(LINES, 99.0) == 1

def test_font_and_wrap():
    font = load_font(40)
    img = Image.new("RGB", (800, 400)); draw = ImageDraw.Draw(img)
    rows = wrap_text("Очень длинная строка " * 10, font, 600, draw)
    assert len(rows) > 1
    assert all(draw.textlength(r, font=font) <= 600 for r in rows)

def test_animator_and_frame_shape(tmp_path):
    paths = []
    for i, color in enumerate(("red", "green", "blue")):
        p = tmp_path / f"bg{i}.jpg"; Image.new("RGB", (640, 360), color).save(p)
        paths.append(p)
    animator = BackgroundAnimator(paths, (320, 180), duration=6.0)
    assert animator.frame(0.0).shape == (180, 320, 3)
    spec = VideoSpec(audio_path=tmp_path / "a.wav", lyrics=LINES, backgrounds=paths,
                     credits=["A", "B", "C"], title="Кино", artist="Группа крови",
                     genre="rock", size=(320, 180), fps=30,
                     output_path=tmp_path / "out.mp4")
    overlay = build_overlay((320, 180))
    frame = render_frame(spec, animator, overlay, 2.0)
    assert frame.shape == (180, 320, 3) and frame.dtype == np.uint8
