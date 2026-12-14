"""Жанровые фоны: подбор фото Unsplash и локальные градиентные варианты."""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

import numpy as np
import requests
from PIL import Image

from config import GENRE_STYLES, GenreStyle, Settings
from utils import sha256_text

log = logging.getLogger("karaoke")

UNSPLASH_RANDOM_URL = "https://api.unsplash.com/photos/random"

_BG_COUNT = 3
_API_TIMEOUT = 20
_IMAGE_TIMEOUT = 30
_NOISE_SIGMA = 5.0
_VIGNETTE_STRENGTH = 0.5

# Запасной стиль для жанра, которого нет в GENRE_STYLES.
_FALLBACK_STYLE = GenreStyle(
    queries=("abstract music background", "stage lights bokeh", "night city glow"),
    palette=("#22314F", "#4C6788", "#8FB8DE"),
    accent="#8FB8DE",
)


@dataclass
class BackgroundSet:
    """Три фоновых изображения и их авторские подписи."""

    paths: list[Path]
    credits: list[str | None]
    credit_urls: list[str | None] = field(default_factory=list)


def _log(logger: logging.Logger | None, level: str, message: str, *args) -> None:
    """Записать в лог, если логгер передан (тесты зовут с ``logger=None``)."""
    if logger is None:
        return
    getattr(logger, level)(message, *args)


def _open_image(fp: BytesIO) -> Image.Image:
    """Открыть изображение; ``Image.open`` ищется в момент вызова (патчится тестами)."""
    return Image.open(fp)


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    """Перевести ``#RRGGBB`` в кортеж каналов."""
    text = value.lstrip("#")
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def _style_for(genre: str) -> GenreStyle:
    """Стиль жанра; для неизвестного жанра — запасной."""
    return GENRE_STYLES.get(genre, _FALLBACK_STYLE)


def fit_image(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Cover-кроп по центру: результат ровно ``size``, режим RGB."""
    target_w, target_h = size
    source = img.convert("RGB")
    width, height = source.size
    scale = max(target_w / width, target_h / height)
    scaled_w = max(target_w, math.ceil(width * scale))
    scaled_h = max(target_h, math.ceil(height * scale))
    resized = source.resize((scaled_w, scaled_h), Image.LANCZOS)
    left = (scaled_w - target_w) // 2
    top = (scaled_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def generate_local_background(genre: str, size: tuple[int, int], seed: int,
                              variant: int) -> Image.Image:
    """Локальный градиентный фон: вертикальный градиент, пятна, шум, виньетка."""
    top_color, bottom_color, accent_color = (
        _hex_to_rgb(value) for value in _style_for(genre).palette
    )
    width, height = size
    rng = np.random.default_rng(seed * 1000 + variant)

    # Вертикальный градиент palette[0] → palette[1].
    t = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    start = np.array(top_color, dtype=np.float32)
    end = np.array(bottom_color, dtype=np.float32)
    gradient = start + (end - start) * t  # (h, 1, 3)
    canvas = np.empty((height, width, 3), dtype=np.float32)
    canvas[:] = gradient

    # 2–3 радиальных пятна цвета palette[2]; центры/радиусы — от зерна варианта.
    xs = np.arange(width, dtype=np.float32)[None, :]
    ys = np.arange(height, dtype=np.float32)[:, None]
    accent = np.array(accent_color, dtype=np.float32)
    for _ in range(int(rng.integers(2, 4))):
        center_x = float(rng.uniform(0.0, width))
        center_y = float(rng.uniform(0.0, height))
        radius = float(rng.uniform(0.25, 0.6) * max(width, height))
        dx = xs - center_x
        dy = ys - center_y
        alpha = np.clip(1.0 - (dx * dx + dy * dy) / (radius * radius), 0.0, 1.0)
        alpha *= alpha
        canvas *= 1.0 - alpha[..., None]
        canvas += accent * alpha[..., None]

    # Гауссов шум σ≈5.
    canvas += rng.normal(0.0, _NOISE_SIGMA, canvas.shape).astype(np.float32)

    # Виньетка: затемнение к краям.
    vx = (xs - width / 2.0) / max(width / 2.0, 1.0)
    vy = (ys - height / 2.0) / max(height / 2.0, 1.0)
    falloff = np.clip((vx * vx + vy * vy) / 2.0, 0.0, 1.0)
    canvas *= (1.0 - _VIGNETTE_STRENGTH * falloff)[..., None]

    np.clip(canvas, 0.0, 255.0, out=canvas)
    return Image.fromarray(canvas.astype(np.uint8))


def generate_local_backgrounds(genre: str, size: tuple[int, int],
                              seed: int) -> list[Image.Image]:
    """Три детерминированных варианта локального фона (0, 1, 2)."""
    return [
        generate_local_background(genre, size, seed, variant)
        for variant in range(_BG_COUNT)
    ]


def save_background_set(directory: Path, images: list[Image.Image],
                        credits: list[str | None],
                        credit_urls: list[str | None]) -> BackgroundSet:
    """Сохранить набор: ``bg1..bgN.jpg`` (quality=90) и ``credits.json``."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    records: list[dict] = []
    for index, image in enumerate(images, start=1):
        path = target / f"bg{index}.jpg"
        image.save(path, format="JPEG", quality=90)
        paths.append(path)
        credit = credits[index - 1] if index - 1 < len(credits) else None
        url = credit_urls[index - 1] if index - 1 < len(credit_urls) else None
        records.append({"credit": credit, "url": url})
    (target / "credits.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return BackgroundSet(
        paths=paths,
        credits=[record["credit"] for record in records],
        credit_urls=[record["url"] for record in records],
    )


def load_background_set(directory: Path) -> BackgroundSet | None:
    """Прочитать набор из кэша; чего-то нет или бито → ``None``."""
    target = Path(directory)
    paths = [target / f"bg{index}.jpg" for index in range(1, _BG_COUNT + 1)]
    credits_file = target / "credits.json"
    if not all(path.is_file() for path in paths) or not credits_file.is_file():
        return None
    try:
        records = json.loads(credits_file.read_text(encoding="utf-8"))
        if not isinstance(records, list) or len(records) < _BG_COUNT:
            return None
        credits = [records[index].get("credit") for index in range(_BG_COUNT)]
        urls = [records[index].get("url") for index in range(_BG_COUNT)]
        for path in paths:
            with Image.open(path) as image:
                image.verify()
    except Exception:  # noqa: BLE001 — битый кэш просто пересобираем заново
        return None
    return BackgroundSet(paths=paths, credits=credits, credit_urls=urls)


def fetch_unsplash(key: str, style: GenreStyle, size: tuple[int, int],
                   session: requests.Session | None = None
                   ) -> tuple[list[Image.Image], list[str], list[str]]:
    """Снять фото по запросам стиля; сбои пропускаются с предупреждением.

    Возвращает ``(изображения, авторы, ссылки)`` — может быть меньше трёх.
    """
    client = session if session is not None else requests.Session()
    headers = {"Authorization": f"Client-ID {key}"}
    images: list[Image.Image] = []
    credits: list[str] = []
    urls: list[str] = []
    for query in style.queries:
        if len(images) >= _BG_COUNT:
            break
        try:
            response = client.get(
                UNSPLASH_RANDOM_URL,
                params={"query": query, "orientation": "landscape",
                        "count": 1, "content_filter": "high"},
                headers=headers,
                timeout=_API_TIMEOUT,
            )
        except Exception as exc:  # noqa: BLE001 — сеть любит падать по-разному
            log.warning("Unsplash: запрос %r не удался: %s", query, exc)
            continue
        if response.status_code != 200:
            log.warning("Unsplash: HTTP %s для запроса %r", response.status_code, query)
            continue
        try:
            payload = response.json()
        except Exception as exc:  # noqa: BLE001
            log.warning("Unsplash: битый JSON для запроса %r: %s", query, exc)
            continue
        photos = payload if isinstance(payload, list) else [payload]
        for photo in photos:
            if len(images) >= _BG_COUNT:
                break
            try:
                photo_url = photo["urls"]["regular"]
                download = client.get(photo_url, timeout=_IMAGE_TIMEOUT)
                if download.status_code != 200:
                    log.warning("Unsplash: не скачалось фото (HTTP %s)",
                                download.status_code)
                    continue
                image = fit_image(_open_image(BytesIO(download.content)), size)
                credit = photo["user"]["name"]
                credit_url = photo["links"]["html"]
            except Exception as exc:  # noqa: BLE001 — одно фото не валит набор
                log.warning("Unsplash: фото не обработано: %s", exc)
                continue
            images.append(image)
            credits.append(credit)
            urls.append(credit_url)
    return images, credits, urls


def ensure_backgrounds(settings: Settings, logger: logging.Logger | None,
                       session: requests.Session | None = None) -> BackgroundSet:
    """Вернуть набор фонов из кэша, с Unsplash или из локальной генерации."""
    directory = Path(settings.cache_dir) / "backgrounds" / settings.genre
    cached = load_background_set(directory)
    if cached is not None and len(cached.paths) == _BG_COUNT:
        _log(logger, "info", "[кэш] использую фоны %s", directory)
        return cached

    size = settings.size
    seed = int(sha256_text(settings.song)[:8], 16)
    images: list[Image.Image] = []
    credits: list[str | None] = []
    urls: list[str | None] = []

    if settings.unsplash_key:
        try:
            fetched_images, fetched_credits, fetched_urls = fetch_unsplash(
                settings.unsplash_key, _style_for(settings.genre), size, session
            )
        except Exception as exc:  # noqa: BLE001 — Unsplash опционален
            _log(logger, "warning", "Unsplash недоступен, беру локальные фоны: %s", exc)
            fetched_images, fetched_credits, fetched_urls = [], [], []
        images = list(fetched_images)
        credits = list(fetched_credits)
        urls = list(fetched_urls)

    # Дополняем локальными вариантами до трёх; нумерация продолжается.
    while len(images) < _BG_COUNT:
        variant = len(images)
        images.append(generate_local_background(settings.genre, size, seed, variant))
        credits.append(None)
        urls.append(None)

    source = "Unsplash" if any(value is not None for value in credits) else "локальные фоны"
    result = save_background_set(directory, images, credits, urls)
    _log(logger, "info", "Фоны: источник %s (%s)", source, directory)
    return result
