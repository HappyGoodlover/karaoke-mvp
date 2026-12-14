"""Кэш пайплайна: ключи стадий, JSON-метаданные и сброс стадий."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Sequence
from pathlib import Path

from config import AUTOLRC_VERSION, RENDERER_VERSION, Settings
from utils import cache_key, sha256_file, sha256_text, song_slug

STAGES = ("download", "lyrics", "separate", "align", "backgrounds", "render")

# Файлы таймингов и рендера, зависящие от стемов/выравнивания.
_TIMING_FILES = ("lyrics.lrc", "lyrics.srt", "lyrics.vtt", "lyrics.json")
_LYRICS_FILES = (
    "lyrics.txt",
    "lyrics_source.json",
    "lyrics.synced.lrc",
    *_TIMING_FILES,
)


def song_cache_dir(settings: Settings) -> Path:
    """Каталог кэша конкретной песни: ``cache/<slug>__<hash8>``."""
    slug = song_slug(settings.song, settings.artist)
    key = cache_key(settings.song, settings.artist)
    return Path(settings.cache_dir) / f"{slug}__{key}"


def load_json(path: Path) -> dict:
    """Прочитать JSON-объект; нет файла или битый/не объект → ``{}``."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_json(path: Path, data: dict) -> None:
    """Записать JSON атомарно: ``<name>.tmp`` + ``os.replace``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(tmp, target)


def align_key(lang: str, model: str, device: str, enhanced: bool,
              lyrics_txt: Path, vocals: Path) -> str:
    """Ключ кэша выравнивания по параметрам и содержимому текста/вокала."""
    payload = "|".join([
        "autolrc",
        AUTOLRC_VERSION,
        lang,
        model,
        device,
        str(enhanced),
        sha256_file(lyrics_txt),
        sha256_file(vocals),
    ])
    return sha256_text(payload)[:16]


def render_key(genre: str, resolution: str, fps: int, lyrics_lrc: Path,
               instrumental: Path, backgrounds: Sequence[Path],
               title: str, artist: str | None) -> str:
    """Ключ кэша рендера по всем влияющим на видео входам."""
    payload = "|".join([
        "render",
        RENDERER_VERSION,
        genre,
        resolution,
        str(fps),
        sha256_file(lyrics_lrc),
        sha256_file(instrumental),
        *[sha256_file(path) for path in backgrounds],
        title,
        artist or "",
    ])
    return sha256_text(payload)[:16]


def _remove_paths(song_dir: Path, names: Sequence[str]) -> None:
    """Удалить перечисленные файлы и каталоги внутри ``song_dir``."""
    for name in names:
        path = song_dir / name
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


def _drop_meta_keys(song_dir: Path, *keys: str) -> None:
    """Убрать ключи из ``meta.json``, если файл существует и не пуст."""
    meta_path = song_dir / "meta.json"
    meta = load_json(meta_path)
    if not meta:
        return
    changed = False
    for key in keys:
        if key in meta:
            meta.pop(key)
            changed = True
    if changed:
        save_json(meta_path, meta)


def reset_stage(settings: Settings, stage: str) -> None:
    """Сбросить стадию и все зависящие от неё артефакты песни."""
    if stage not in STAGES:
        raise ValueError(
            f"неизвестная стадия {stage!r}; допустимо: {', '.join(STAGES)}"
        )
    song_dir = song_cache_dir(settings)

    if stage == "download":
        shutil.rmtree(song_dir, ignore_errors=True)
    elif stage == "lyrics":
        _remove_paths(song_dir, (*_LYRICS_FILES, "render.json"))
        _drop_meta_keys(song_dir, "align_key", "render_key", "lang")
    elif stage == "separate":
        _remove_paths(
            song_dir,
            ("vocals.wav", "instrumental.wav", "demucs", *_TIMING_FILES, "render.json"),
        )
        _drop_meta_keys(song_dir, "align_key", "render_key")
    elif stage == "align":
        _remove_paths(song_dir, (*_TIMING_FILES, "render.json"))
        _drop_meta_keys(song_dir, "align_key", "render_key")
    elif stage == "backgrounds":
        shutil.rmtree(
            Path(settings.cache_dir) / "backgrounds" / settings.genre,
            ignore_errors=True,
        )
        _remove_paths(song_dir, ("render.json",))
    elif stage == "render":
        _remove_paths(song_dir, ("render.json",))


def resolve_output_path(settings: Settings, slug: str, genre: str,
                        resolution: str) -> Path:
    """Подобрать не занятое имя выходного MP4 (или явный ``--output``)."""
    if settings.output_path is not None:
        return Path(settings.output_path)
    output_dir = Path(settings.output_dir)
    candidate = output_dir / f"{slug}_karaoke.mp4"
    if not candidate.exists():
        return candidate
    candidate = output_dir / f"{slug}_{genre}_karaoke.mp4"
    if not candidate.exists():
        return candidate
    candidate = output_dir / f"{slug}_{genre}_{resolution}_karaoke.mp4"
    if not candidate.exists():
        return candidate
    index = 2
    while True:
        candidate = (
            output_dir / f"{slug}_{genre}_{resolution}_{index}_karaoke.mp4"
        )
        if not candidate.exists():
            return candidate
        index += 1
