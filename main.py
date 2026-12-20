"""CLI и точка входа: разбор аргументов, проверка окружения и запуск пайплайна."""

from __future__ import annotations

import argparse
import importlib.util
import logging
import os
import sys
from pathlib import Path

from backgrounds import ensure_backgrounds
from cache import STAGES
from config import GENRES, PROJECT_ROOT, Settings, load_env
from downloader import download_track
from lyrics.transcribe import transcribe_audio
from lyrics_sync import align_with_fallback, ensure_reference_lyrics
from pipeline import KaraokePipeline
from search.adapters import DEFAULT_SOURCES, parse_sources
from separator import separate
from utils import (KaraokeError, SetupError, ensure_ffmpeg, setup_logging)
from video_builder import build_video, load_font

logger = logging.getLogger("karaoke")

_REQUIRED_MODULES = (
    "torch",
    "demucs",
    "autolrc",
    "moviepy",
    "yt_dlp",
    "stable_whisper",
)
_TORCH_HINT = (
    "pip install torch --index-url https://download.pytorch.org/whl/cu124 "
    "(или CPU-сборку: --index-url https://download.pytorch.org/whl/cpu)"
)
_PIP_HINT = "pip install -r requirements.txt"


def build_parser() -> argparse.ArgumentParser:
    """Собрать парсер аргументов командной строки."""
    parser = argparse.ArgumentParser(
        prog="karaoke-mvp",
        description="Караоке-клип из песни: поиск, разделение, выравнивание и рендер.",
    )
    parser.add_argument("--song", required=True, help="исполнитель - название")
    parser.add_argument("--artist", default=None)
    parser.add_argument("--genre", choices=GENRES, default="pop")
    parser.add_argument("--lang", default=None)
    parser.add_argument("--lyrics", type=Path, default=None)
    parser.add_argument("--audio", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path,
                        default=PROJECT_ROOT / "output")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--resolution", choices=("1080p", "720p"),
                        default=None)
    parser.add_argument("--quality", dest="resolution",
                        choices=("1080p", "720p"), default=None,
                        help="синоним --resolution")
    parser.add_argument("--whisper-model",
                        choices=("base", "small", "medium", "large-v3"),
                        default="small")
    parser.add_argument("--demucs-model", default=None)
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"),
                        default="auto")
    parser.add_argument("--unsplash-key", default=None)
    parser.add_argument("--cookies-from-browser", default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--force-stage", choices=STAGES, default=None)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument(
        "--sources", default=None,
        help=(
            "источники поиска через запятую: "
            f"{','.join(DEFAULT_SOURCES)} (по умолчанию все; yt — только YouTube)"
        ),
    )
    parser.add_argument(
        "--prefer-official", action="store_true",
        help="сильнее предпочитать официальные каталоги/каналы",
    )
    parser.add_argument(
        "--no-fallback-transcribe", action="store_true",
        help="не распознавать текст через Whisper, если LRCLIB ничего не нашёл",
    )
    parser.add_argument(
        "--rank-explain", action="store_true",
        help="печатать в лог таблицу оценок всех кандидатов",
    )
    parser.add_argument("--version", action="version", version="karaoke-mvp 0.2")
    return parser


def parse_settings(argv: list[str] | None = None) -> Settings:
    """Разобрать CLI в `Settings`, подставив ключ Unsplash и источники."""
    load_env()
    args = build_parser().parse_args(argv)
    try:
        sources = parse_sources(args.sources)
    except ValueError as exc:
        raise SetupError(
            "настройки", str(exc),
            hint="пример: --sources yt,soundcloud,deezer,yandex,spotify,vk,bandcamp",
        ) from exc
    return Settings(
        song=args.song,
        artist=args.artist,
        genre=args.genre,
        lang=args.lang,
        lyrics_path=args.lyrics,
        audio_path=args.audio,
        output_dir=args.output_dir,
        output_path=args.output,
        resolution=args.resolution or "1080p",
        whisper_model=args.whisper_model,
        demucs_model=args.demucs_model,
        device=args.device,
        unsplash_key=args.unsplash_key or os.getenv("UNSPLASH_ACCESS_KEY"),
        cookies_from_browser=args.cookies_from_browser,
        force=args.force,
        force_stage=args.force_stage,
        verbose=args.verbose,
        sources=sources,
        prefer_official=args.prefer_official,
        rank_explain=args.rank_explain,
        fallback_transcribe=not args.no_fallback_transcribe,
    )


def ensure_environment(settings: Settings) -> None:
    """Проверить Python, ffmpeg, зависимости и шрифт с кириллицей."""
    if sys.version_info < (3, 11):
        raise SetupError(
            "окружение",
            "нужен Python 3.11+",
            hint="py -3.12 -m venv .venv",
        )
    ensure_ffmpeg(PROJECT_ROOT)
    for name in _REQUIRED_MODULES:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            hint = _TORCH_HINT if name == "torch" else _PIP_HINT
            raise SetupError(
                "окружение",
                f"не установлена зависимость: {name}",
                hint=hint,
            )
    try:
        load_font(32)
    except Exception as exc:  # noqa: BLE001 — любые сбои загрузки шрифта
        raise SetupError(
            "окружение",
            "не найден шрифт с кириллицей",
        ) from exc
    logger.info("Окружение в порядке")


def run(settings: Settings) -> Path:
    """Выполнить пайплайн из шести стадий и вернуть путь к готовому MP4."""
    pipeline = KaraokePipeline(
        settings,
        logger=logger,
        download_track=download_track,
        ensure_reference_lyrics=ensure_reference_lyrics,
        separate=separate,
        align_with_fallback=align_with_fallback,
        ensure_backgrounds=ensure_backgrounds,
        build_video=build_video,
        ensure_environment=ensure_environment,
        transcribe_audio=transcribe_audio,
        setup_logging_fn=setup_logging,
    )
    return pipeline.run()


def execute(argv: list[str] | None = None) -> tuple[int, Path | None]:
    """Разобрать аргументы и выполнить пайплайн: (код возврата, путь к MP4)."""
    try:
        settings = parse_settings(argv)
        output = run(settings)
        return 0, output
    except KaraokeError as exc:
        print(f"ОШИБКА [{exc.stage}]: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"Подсказка: {exc.hint}", file=sys.stderr)
        return 1, None
    except KeyboardInterrupt:
        print("Прервано пользователем", file=sys.stderr)
        return 130, None


def main(argv: list[str] | None = None) -> int:
    """Точка входа CLI: 0 — успех, 1 — ошибка пайплайна, 130 — Ctrl+C."""
    code, _output = execute(argv)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
