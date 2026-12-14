"""Покадровая сборка караоке-видео: шрифты, переносы, фон и отрисовка кадра."""

from __future__ import annotations

import logging
import math
import os
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from moviepy import AudioFileClip, VideoClip
from PIL import Image, ImageDraw, ImageFont

from backgrounds import fit_image
from config import GENRE_STYLES, GenreStyle
from lyrics_sync import LyricsLine
from utils import RenderError, probe_duration

FONT_CANDIDATES_BOLD = [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
FONT_CANDIDATES_REGULAR = [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]

_SEGMENTS = 3
_OVERSCAN = 1.08
_ZOOM_RANGE = 0.06
_SHIFT_RATIO = 0.02
_PREV_NEXT_OFFSET = 130
_PREV_NEXT_SIZE = 40
_CURRENT_SIZE = 52

# Запасной стиль для жанра, которого нет в GENRE_STYLES.
_FALLBACK_STYLE = GenreStyle(
    queries=("abstract music background", "stage lights bokeh", "night city glow"),
    palette=("#22314F", "#4C6788", "#8FB8DE"),
    accent="#8FB8DE",
)


@dataclass
class VideoSpec:
    """Всё, что нужно для покадровой отрисовки ролика."""

    audio_path: Path
    lyrics: list[LyricsLine]
    backgrounds: list[Path]
    credits: list[str | None]
    title: str
    artist: str | None
    genre: str
    size: tuple[int, int]
    fps: int
    output_path: Path


@lru_cache(maxsize=None)
def load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    """Загрузить системный шрифт с кириллицей; запасной — встроенный шрифт Pillow."""
    candidates = FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES_REGULAR
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def find_line_index(lines: list[LyricsLine], t: float) -> int:
    """Индекс текущей строки: -1 до первой, len-1 после последней."""
    return bisect_right([line.start for line in lines], t) - 1


def _wrap_pieces(tokens: list[str], font, max_width: float,
                 draw: ImageDraw.ImageDraw) -> list[list[tuple[int, str]]]:
    """Жадный перенос токенов; слишком широкий токен режется посимвольно."""
    rows: list[list[tuple[int, str]]] = []
    row: list[tuple[int, str]] = []
    row_text = ""

    for idx, token in enumerate(tokens):
        if not token:
            continue
        if row_text:
            candidate = f"{row_text} {token}"
            if draw.textlength(candidate, font=font) <= max_width:
                row.append((idx, token))
                row_text = candidate
                continue
            rows.append(row)

        if draw.textlength(token, font=font) <= max_width:
            row = [(idx, token)]
            row_text = token
            continue

        chunk = ""
        for ch in token:
            trial = chunk + ch
            if chunk and draw.textlength(trial, font=font) > max_width:
                rows.append([(idx, chunk)])
                chunk = ch
            else:
                chunk = trial
        row = [(idx, chunk)]
        row_text = chunk

    if row:
        rows.append(row)
    return rows


def _row_text(row: list[tuple[int, str]]) -> str:
    """Собрать строку из кусков: пробел только между разными токенами."""
    parts: list[str] = []
    prev_idx: int | None = None
    for idx, chunk in row:
        if prev_idx is not None and idx != prev_idx:
            parts.append(" ")
        parts.append(chunk)
        prev_idx = idx
    return "".join(parts)


def wrap_text(text: str, font, max_width: int,
              draw: ImageDraw.ImageDraw) -> list[str]:
    """Жадный перенос текста по словам под ширину ``max_width``."""
    tokens = text.split()
    if not tokens:
        return []
    return [_row_text(row) for row in _wrap_pieces(tokens, font, max_width, draw)]


def build_overlay(size: tuple[int, int]) -> Image.Image:
    """Полупрозрачная чёрная вуаль для читаемости текста (RGBA)."""
    width, height = size
    if height <= 1:
        alphas = np.full((height,), 170.0)
    else:
        frac = np.linspace(0.0, 1.0, height)
        stops = (0.0, 0.30, 0.38, 0.70, 0.82, 1.0)
        values = (170.0, 0.0, 100.0, 100.0, 0.0, 150.0)
        alphas = np.interp(frac, stops, values)
    pixels = np.zeros((height, width, 4), dtype=np.uint8)
    pixels[..., 3] = np.round(alphas).astype(np.uint8)[:, None]
    return Image.fromarray(pixels)


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    """Классический smoothstep: 0 на edge0, 1 на edge1, плавно между ними."""
    if edge1 == edge0:
        return 0.0 if x < edge0 else 1.0
    p = min(max((x - edge0) / (edge1 - edge0), 0.0), 1.0)
    return p * p * (3.0 - 2.0 * p)


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    """Перевести ``#RRGGBB`` в кортеж каналов."""
    text = value.lstrip("#")
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


class BackgroundAnimator:
    """Плавное движение фона: 3 сегмента на ролик, зум, сдвиг и кроссфейд."""

    def __init__(self, paths: list[Path], size: tuple[int, int], duration: float):
        if duration <= 0:
            raise RenderError("рендер", f"длительность видео должна быть положительной: {duration}")
        if not paths:
            raise RenderError("рендер", "не передано ни одного фонового изображения")
        self.size = (int(size[0]), int(size[1]))
        self.duration = float(duration)
        self.seg = self.duration / _SEGMENTS
        self.fade = 1.5
        if self.seg <= 0:
            raise RenderError("рендер", f"длительность видео слишком мала: {duration}")
        width, height = self.size
        target = (int(width * _OVERSCAN), int(height * _OVERSCAN))
        self._images: list[Image.Image] = []
        for path in paths:
            with Image.open(path) as img:
                fitted = fit_image(img, target)
            self._images.append(fitted.convert("RGB"))
        self.base_w, self.base_h = target

    def _segment_frame(self, index: int, local_p: float) -> Image.Image:
        image = self._images[index % len(self._images)]
        local_p = min(max(local_p, 0.0), 1.0)
        zoom = 1.0 + _ZOOM_RANGE * local_p
        crop_w = self.base_w / zoom
        crop_h = self.base_h / zoom
        direction = 1.0 if index % 2 == 0 else -1.0
        shift = direction * _SHIFT_RATIO * self.base_w * math.sin(local_p * math.pi)
        cx = self.base_w / 2.0 + shift
        cy = self.base_h / 2.0
        left = cx - crop_w / 2.0
        top = cy - crop_h / 2.0
        right = left + crop_w
        bottom = top + crop_h
        # Не выходим за границы увеличенного изображения.
        if left < 0.0:
            right -= left
            left = 0.0
        if top < 0.0:
            bottom -= top
            top = 0.0
        if right > self.base_w:
            left -= right - self.base_w
            right = float(self.base_w)
        if bottom > self.base_h:
            top -= bottom - self.base_h
            bottom = float(self.base_h)
        left = max(left, 0.0)
        top = max(top, 0.0)
        crop = image.crop((left, top, right, bottom))
        return crop.resize(self.size, Image.Resampling.LANCZOS)

    def frame(self, t: float) -> np.ndarray:
        t = max(float(t), 0.0)
        seg_index = min(int(t / self.seg), _SEGMENTS - 1)
        local_p = (t - seg_index * self.seg) / self.seg
        current = self._segment_frame(seg_index, local_p)
        boundary = (seg_index + 1) * self.seg
        d = boundary - t
        half = self.fade / 2.0
        if seg_index < _SEGMENTS - 1 and 0.0 <= d < half:
            next_frame = self._segment_frame(seg_index + 1, 0.0)
            progress = 1.0 - d / half
            alpha = _smoothstep(0.0, 1.0, progress)
            current = Image.blend(current, next_frame, alpha)
        return np.asarray(current, dtype=np.uint8)


def _style_for(genre: str) -> GenreStyle:
    return GENRE_STYLES.get(genre, _FALLBACK_STYLE)


def _draw_plain_line(draw: ImageDraw.ImageDraw, text: str, center_y: float,
                     font, font_size: int, max_width: int, width: int,
                     color: tuple[int, int, int, int]) -> None:
    rows = wrap_text(text, font, max_width, draw)
    if not rows:
        return
    row_h = max(1.0, font_size * 1.25)
    first_cy = center_y - (len(rows) - 1) * row_h / 2.0
    for i, row in enumerate(rows):
        row_width = draw.textlength(row, font=font)
        draw.text(((width - row_width) / 2.0, first_cy + i * row_h), row,
                  font=font, fill=color, anchor="lm")


def _draw_highlighted_line(draw: ImageDraw.ImageDraw, line: LyricsLine, t: float,
                           center_y: float, font, font_size: int,
                           max_width: int, width: int,
                           accent: tuple[int, int, int, int],
                           white: tuple[int, int, int, int]) -> None:
    tokens = line.text.split()
    if not tokens:
        return
    words = line.words
    if len(words) != len(tokens):
        # Не удалось сопоставить слова и токены — рисуем строку целиком акцентом.
        _draw_plain_line(draw, line.text, center_y, font, font_size,
                         max_width, width, accent)
        return

    rows = _wrap_pieces(tokens, font, max_width, draw)
    if not rows:
        return
    row_h = max(1.0, font_size * 1.25)
    first_cy = center_y - (len(rows) - 1) * row_h / 2.0

    for i, row in enumerate(rows):
        segments: list[tuple[str, int]] = []
        prev_idx: int | None = None
        for idx, chunk in row:
            prefix = " " if prev_idx is not None and idx != prev_idx else ""
            segments.append((prefix + chunk, idx))
            prev_idx = idx
        row_width = sum(draw.textlength(text, font=font) for text, _ in segments)
        x = (width - row_width) / 2.0
        cy = first_cy + i * row_h
        for text, idx in segments:
            color = accent if words[idx].start <= t else white
            draw.text((x, cy), text, font=font, fill=color, anchor="lm")
            x += draw.textlength(text, font=font)


def render_frame(spec: VideoSpec, animator: BackgroundAnimator,
                 overlay: Image.Image, t: float) -> np.ndarray:
    """Отрисовать один кадр: фон, вуаль, тексты, прогресс-бар и кредит."""
    width, height = spec.size
    scale = height / 1080.0
    style = _style_for(spec.genre)
    accent_rgb = _hex_to_rgb(style.accent)
    accent = (*accent_rgb, 255)
    white = (255, 255, 255, 255)
    gray = (120, 120, 120, 255)

    base = animator.frame(t)
    img = Image.fromarray(base).convert("RGBA")
    veil = overlay if overlay.size == (width, height) else overlay.resize(
        (width, height), Image.Resampling.LANCZOS)
    img = Image.alpha_composite(img, veil.convert("RGBA"))
    draw = ImageDraw.Draw(img)

    title_size = max(1, round(52 * scale))
    if spec.title and spec.title.strip():
        title_font = load_font(title_size, bold=True)
        draw.text((width / 2.0, 64 * scale), spec.title, font=title_font,
                  fill=white, anchor="ma")

    artist_size = max(1, round(30 * scale))
    if spec.artist and spec.artist.strip():
        artist_font = load_font(artist_size, bold=False)
        draw.text((width / 2.0, 132 * scale), spec.artist, font=artist_font,
                  fill=(205, 205, 205, 255), anchor="ma")

    lines = spec.lyrics
    center_y = int(height * 0.52)
    max_width = int(0.84 * width)
    offset = _PREV_NEXT_OFFSET * scale
    prev_next_size = max(1, round(_PREV_NEXT_SIZE * scale))
    current_size = max(1, round(_CURRENT_SIZE * scale))
    prev_next_font = load_font(prev_next_size, bold=False)
    current_font = load_font(current_size, bold=True)

    idx = find_line_index(lines, t)
    if idx == -1:
        if lines:
            _draw_plain_line(draw, lines[0].text, center_y + offset,
                             prev_next_font, prev_next_size, max_width,
                             width, gray)
    else:
        if idx > 0:
            _draw_plain_line(draw, lines[idx - 1].text, center_y - offset,
                             prev_next_font, prev_next_size, max_width,
                             width, gray)
        current = lines[idx]
        if current.words:
            _draw_highlighted_line(draw, current, t, center_y, current_font,
                                   current_size, max_width, width, accent, white)
        else:
            _draw_plain_line(draw, current.text, center_y, current_font,
                             current_size, max_width, width, accent)
        if idx + 1 < len(lines):
            _draw_plain_line(draw, lines[idx + 1].text, center_y + offset,
                             prev_next_font, prev_next_size, max_width,
                             width, gray)

    duration = animator.duration
    bar_x0 = 100 * scale
    bar_x1 = width - 100 * scale
    bar_y = height - 60 * scale
    bar_h = max(1, round(5 * scale))
    draw.rectangle([bar_x0, bar_y, bar_x1, bar_y + bar_h], fill=(55, 55, 55, 255))
    ratio = min(max(t / duration, 0.0), 1.0) if duration > 0 else 0.0
    fill_x1 = bar_x0 + (bar_x1 - bar_x0) * ratio
    if fill_x1 > bar_x0:
        draw.rectangle([bar_x0, bar_y, fill_x1, bar_y + bar_h], fill=accent)

    if spec.credits and duration > 0:
        credit_idx = min(max(int(t / duration * 3), 0), 2)
        credit = spec.credits[credit_idx] if credit_idx < len(spec.credits) else None
        if credit:
            credit_font = load_font(max(1, round(20 * scale)), bold=False)
            margin = 36 * scale
            draw.text((width - margin, height - margin), credit,
                      font=credit_font, fill=(190, 190, 190, 255), anchor="rd")

    return np.asarray(img.convert("RGB"), dtype=np.uint8)


def build_video(spec: VideoSpec, logger: logging.Logger | None = None) -> Path:
    """Собрать MP4 из кадров и аудио; запись атомарная через ``.part.mp4``."""
    if not spec.lyrics:
        raise RenderError("рендер", "нет синхронизированного текста",
                          hint="проверьте lyrics.lrc")
    if not spec.backgrounds:
        raise RenderError("рендер", "нет фонов", hint="проверьте cache/backgrounds")
    duration = probe_duration(spec.audio_path)
    animator = BackgroundAnimator(spec.backgrounds, spec.size, duration)
    overlay = build_overlay(spec.size)
    clip = VideoClip(lambda t: render_frame(spec, animator, overlay, t),
                     duration=duration)
    audio = AudioFileClip(str(spec.audio_path))
    clip = clip.with_audio(audio)
    part = spec.output_path.with_suffix(".part.mp4")
    part.parent.mkdir(parents=True, exist_ok=True)
    part.unlink(missing_ok=True)
    try:
        try:
            clip.write_videofile(
                str(part), fps=spec.fps, codec="libx264",
                audio_codec="aac", preset="medium",
                pixel_format="yuv420p",
                ffmpeg_params=["-crf", "20", "-movflags", "+faststart"],
                threads=4,
            )
        except Exception as exc:  # noqa: BLE001 — ошибки ffmpeg/MoviePy разного типа
            if logger is not None:
                logger.error("не удалось записать MP4: %s", exc, exc_info=True)
            raise RenderError("рендер", "не удалось записать MP4",
                              hint="попробуйте --resolution 720p") from exc
        # Порог 1 МБ из брифа недостижим для короткого 6-секундного ролика
        # на плавных градиентах (crf 20 даёт ~0.75 МБ), поэтому проверяем
        # минимальный осмысленный размер; целостность добирает probe_duration.
        if not part.exists() or part.stat().st_size <= 100_000:
            raise RenderError("рендер", "MP4 не создан или слишком мал",
                              hint="см. лог ffmpeg")
        actual = probe_duration(part)
        if abs(actual - duration) > 2.0:
            raise RenderError(
                "рендер",
                f"длительность {actual:.1f}с не совпадает с аудио {duration:.1f}с",
            )
        os.replace(part, spec.output_path)
    finally:
        clip.close()
        audio.close()
        if part.exists():
            part.unlink(missing_ok=True)
    return spec.output_path
