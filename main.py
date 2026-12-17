"""CLI и оркестрация пайплайна: шесть стадий с кэшем и управлением сбросом."""

from __future__ import annotations

import argparse
import importlib.util
import logging
import os
import shutil
import sys
from pathlib import Path

from backgrounds import ensure_backgrounds
from cache import (STAGES, align_key, load_json, render_key, reset_stage,
                   resolve_output_path, save_json, song_cache_dir)
from config import CACHE_SCHEMA, GENRES, PROJECT_ROOT, Settings, load_env
from downloader import Track, download_track
from lyrics_sync import (align_with_fallback, detect_language,
                         ensure_reference_lyrics, is_alignment_plausible,
                         read_lrc)
from separator import separate
from utils import (KaraokeError, SetupError, ensure_ffmpeg, probe_duration,
                   resolve_device, setup_logging, sha256_file, song_slug)
from video_builder import VideoSpec, build_video, load_font

logger = logging.getLogger("karaoke")

_SOURCE_SUFFIXES = (".mp3", ".wav", ".flac", ".m4a")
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
                        default="1080p")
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
    parser.add_argument("--version", action="version", version="karaoke-mvp 0.1")
    return parser


def parse_settings(argv: list[str] | None = None) -> Settings:
    """Разобрать CLI в `Settings`, подставив ключ Unsplash из окружения."""
    load_env()
    args = build_parser().parse_args(argv)
    return Settings(
        song=args.song,
        artist=args.artist,
        genre=args.genre,
        lang=args.lang,
        lyrics_path=args.lyrics,
        audio_path=args.audio,
        output_dir=args.output_dir,
        output_path=args.output,
        resolution=args.resolution,
        whisper_model=args.whisper_model,
        demucs_model=args.demucs_model,
        device=args.device,
        unsplash_key=args.unsplash_key or os.getenv("UNSPLASH_ACCESS_KEY"),
        cookies_from_browser=args.cookies_from_browser,
        force=args.force,
        force_stage=args.force_stage,
        verbose=args.verbose,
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


def _find_source(song_dir: Path) -> Path | None:
    """Найти сохранённый исходник песни в каталоге кэша."""
    for suffix in _SOURCE_SUFFIXES:
        candidate = Path(song_dir) / f"source{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _valid_source(path: Path | None) -> bool:
    """Существует ли файл и читается ли его длительность (> 0)."""
    if path is None:
        return False
    candidate = Path(path)
    if not candidate.is_file():
        return False
    try:
        return probe_duration(candidate) > 0
    except (KaraokeError, OSError):
        return False


def _valid_alignment(lrc_path: Path, audio: Path) -> bool:
    """Кэшированный LRC парсится и не выглядит схлопнутым."""
    try:
        lines = read_lrc(lrc_path, probe_duration(audio))
    except (KaraokeError, OSError):
        return False
    return is_alignment_plausible(lines)


def _track_from_meta(meta: dict, source: Path) -> Track:
    """Восстановить `Track` из `meta.json` для кэшированного аудио."""
    duration = meta.get("duration")
    if duration is not None:
        try:
            duration = float(duration)
        except (TypeError, ValueError):
            duration = None
    if duration is None:
        try:
            duration = probe_duration(source)
        except KaraokeError:
            duration = None
    return Track(
        title=str(meta.get("title") or meta.get("query") or Path(source).stem),
        artist=meta.get("artist"),
        duration=duration,
        source_path=Path(source),
        video_id=meta.get("video_id"),
        webpage_url=meta.get("webpage_url"),
    )


def _remove_stale_sources(song_dir: Path, keep: Path) -> None:
    """Удалить прежние ``source.*`` с другим расширением после новой загрузки."""
    keep_resolved = keep.resolve()
    for suffix in _SOURCE_SUFFIXES:
        candidate = Path(song_dir) / f"source{suffix}"
        if candidate.is_file() and candidate.resolve() != keep_resolved:
            candidate.unlink(missing_ok=True)


def _unlink_files(song_dir: Path, names: tuple[str, ...]) -> None:
    """Удалить перечисленные файлы в каталоге песни (если есть)."""
    for name in names:
        (Path(song_dir) / name).unlink(missing_ok=True)


def _invalidate_after_source_change(song_dir: Path, meta: dict) -> None:
    """Сменить источник: сбросить стемы, тайминги и рендер, сохранив текст."""
    song_dir = Path(song_dir)
    _unlink_files(song_dir, (
        "vocals.wav",
        "instrumental.wav",
        "lyrics.lrc",
        "lyrics.srt",
        "lyrics.vtt",
        "lyrics.json",
        "render.json",
    ))
    demucs = song_dir / "demucs"
    if demucs.is_dir():
        shutil.rmtree(demucs, ignore_errors=True)
    for key in ("align_key", "render_key"):
        meta.pop(key, None)


def _invalidate_lyrics_and_render(song_dir: Path) -> None:
    """Удалить ``lyrics.*`` и ``render.*`` при смене названия/исполнителя/длительности."""
    song_dir = Path(song_dir)
    for pattern in ("lyrics.*", "render.*"):
        for path in song_dir.glob(pattern):
            if path.is_file():
                path.unlink(missing_ok=True)


def run(settings: Settings) -> Path:
    """Выполнить пайплайн из шести стадий и вернуть путь к готовому MP4."""
    setup_logging(settings.verbose)
    ensure_environment(settings)
    if settings.force:
        shutil.rmtree(song_cache_dir(settings), ignore_errors=True)
    if settings.force_stage:
        reset_stage(settings, settings.force_stage)

    song_dir = song_cache_dir(settings)
    song_dir.mkdir(parents=True, exist_ok=True)
    meta = load_json(song_dir / "meta.json")
    if meta and meta.get("schema") != CACHE_SCHEMA:
        logger.warning("Несовместимая схема кэша — пересоздаю %s", song_dir)
        shutil.rmtree(song_dir)
        song_dir.mkdir(parents=True)
        meta = {}
    meta.update({
        "schema": CACHE_SCHEMA,
        "query": settings.song,
        "genre": settings.genre,
    })

    # 1/6 download
    logger.info("[1/6] Аудио: поиск или скачивание")
    source = _find_source(song_dir)
    fresh = False
    if settings.audio_path:
        audio_path = Path(settings.audio_path)
        if not audio_path.is_file():
            raise KaraokeError(
                "аудио",
                f"файл не найден: {audio_path}",
                hint="проверьте путь в --audio",
            )
        new_hash = sha256_file(audio_path)
        if (
            source
            and _valid_source(source)
            and meta.get("local_audio_hash") == new_hash
        ):
            track = _track_from_meta(meta, source)
            logger.info("[кэш] использую аудио %s", source)
        else:
            track = download_track(settings, song_dir, logger)
            fresh = True
            meta["local_audio_hash"] = new_hash
    else:
        meta.pop("local_audio_hash", None)
        if (
            source
            and _valid_source(source)
            and (meta.get("video_id") or meta.get("source_hash"))
        ):
            track = _track_from_meta(meta, source)
            logger.info("[кэш] использую аудио %s", source)
        else:
            track = download_track(settings, song_dir, logger)
            fresh = True

    source = Path(track.source_path)
    if fresh:
        _remove_stale_sources(song_dir, source)

    new_source_hash = sha256_file(source)
    if meta.get("source_hash") not in (None, new_source_hash):
        _invalidate_after_source_change(song_dir, meta)
    meta["source_hash"] = new_source_hash

    if fresh:
        previous = (meta.get("title"), meta.get("artist"), meta.get("duration"))
        had_identity = any(
            key in meta for key in ("title", "artist", "duration")
        )
        meta.update({
            "title": track.title,
            "artist": track.artist,
            "duration": track.duration,
            "video_id": track.video_id,
            "webpage_url": track.webpage_url,
            "source_path": str(source),
        })
        save_json(song_dir / "download_info.json", {
            "title": track.title,
            "artist": track.artist,
            "duration": track.duration,
            "video_id": track.video_id,
            "webpage_url": track.webpage_url,
            "source_path": str(source),
            "query": settings.song,
            "local": settings.audio_path is not None,
        })
        if had_identity and previous != (track.title, track.artist, track.duration):
            _invalidate_lyrics_and_render(song_dir)
            for key in ("align_key", "render_key", "lang"):
                meta.pop(key, None)
    save_json(song_dir / "meta.json", meta)

    # 2/6 lyrics
    logger.info("[2/6] Текст песни")
    lyrics_txt = song_dir / "lyrics.txt"
    existing_text = (
        lyrics_txt.read_text(encoding="utf-8", errors="replace")
        if lyrics_txt.exists()
        else ""
    )
    if not existing_text.strip():
        bundle = ensure_reference_lyrics(settings, track, song_dir)
        lyrics_txt.write_text(bundle.text + "\n", encoding="utf-8")
        if bundle.synced_lrc:
            (song_dir / "lyrics.synced.lrc").write_text(
                bundle.synced_lrc, encoding="utf-8"
            )
        save_json(song_dir / "lyrics_source.json", {
            "source": bundle.source,
            "record_id": bundle.record_id,
            "track_name": bundle.track_name,
            "artist_name": bundle.artist_name,
            "synced": bool(bundle.synced_lrc),
            "synced_lrc": "lyrics.synced.lrc" if bundle.synced_lrc else None,
            "user_lyrics_path": (
                str(settings.lyrics_path) if bundle.source == "user" else None
            ),
        })
    else:
        logger.info("[кэш] использую текст")
    lang = (
        settings.lang
        or meta.get("lang")
        or detect_language(
            lyrics_txt.read_text(encoding="utf-8", errors="replace")
        )
    )
    meta["lang"] = lang
    save_json(song_dir / "meta.json", meta)

    # 3/6 separate
    logger.info("[3/6] Отделение вокала (Demucs)")
    vocals = song_dir / "vocals.wav"
    instrumental = song_dir / "instrumental.wav"
    if not (_valid_source(vocals) and _valid_source(instrumental)):
        device = resolve_device(settings.device)
        separate(
            source,
            song_dir,
            device=device,
            model=settings.demucs_model,
            project_root=PROJECT_ROOT,
            logger=logger,
        )
        meta["device"] = device
        save_json(song_dir / "meta.json", meta)
    else:
        logger.info("[кэш] использую стемы")
    device = meta.get("device") or resolve_device(settings.device)

    # 4/6 align
    logger.info("[4/6] Синхронизация текста (autolrc)")
    a_key = align_key(
        lang, settings.whisper_model, device, True, lyrics_txt, vocals
    )
    lrc_path = song_dir / "lyrics.lrc"
    if not (
        lrc_path.exists()
        and meta.get("align_key") == a_key
        and _valid_alignment(lrc_path, vocals)
    ):
        synced = song_dir / "lyrics.synced.lrc"
        align_with_fallback(
            vocals,
            lyrics_txt,
            song_dir,
            title=track.title,
            artist=track.artist,
            lang=lang,
            model=settings.whisper_model,
            device=device,
            project_root=PROJECT_ROOT,
            synced_lrc=synced if synced.exists() else None,
            logger=logger,
            fallback_audio=source,
        )
        meta["align_key"] = a_key
        save_json(song_dir / "meta.json", meta)
    else:
        logger.info("[кэш] использую тайминги")

    # 5/6 backgrounds
    logger.info("[5/6] Жанровые фоны")
    backgrounds = ensure_backgrounds(settings, logger)

    # 6/6 render
    logger.info("[6/6] Сборка видео (MoviePy)")
    r_key = render_key(
        settings.genre,
        settings.resolution,
        settings.fps,
        lrc_path,
        instrumental,
        list(backgrounds.paths),
        track.title,
        track.artist,
    )
    explicit_output = (
        str(settings.output_path) if settings.output_path is not None else None
    )
    output_dir = str(settings.output_dir)
    render_meta = load_json(song_dir / "render.json")
    if (
        render_meta.get("key") == r_key
        and Path(render_meta.get("path", "")).exists()
        and render_meta.get("output") == explicit_output
        and (
            explicit_output is not None
            or render_meta.get("output_dir") == output_dir
        )
    ):
        logger.info("[кэш] готовое видео: %s", render_meta["path"])
        save_json(song_dir / "meta.json", meta)
        return Path(render_meta["path"])
    out = resolve_output_path(
        settings,
        song_slug(track.title, track.artist),
        settings.genre,
        settings.resolution,
    )
    spec = VideoSpec(
        audio_path=instrumental,
        lyrics=read_lrc(lrc_path, probe_duration(instrumental)),
        backgrounds=backgrounds.paths,
        credits=backgrounds.credits,
        title=track.title,
        artist=track.artist,
        genre=settings.genre,
        size=settings.size,
        fps=settings.fps,
        output_path=out,
    )
    build_video(spec, logger)
    save_json(song_dir / "render.json", {
        "key": r_key,
        "path": str(out),
        "genre": settings.genre,
        "resolution": settings.resolution,
        "output_dir": output_dir,
        "output": explicit_output,
    })
    save_json(song_dir / "meta.json", meta)
    logger.info("Готово: %s", out)
    return out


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
