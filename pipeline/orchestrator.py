"""KaraokePipeline: шесть стадий с кэшем и подменяемыми зависимостями.

Порядок стадий: download/search+rank (аудио) → lyrics (LRCLIB или
fallback-транскрипция) → separate (Demucs) → align (autolrc или тайминги
Whisper) → backgrounds → render. Зависимости передаются снаружи (callables),
поэтому `main.run` сохраняет прежние тестовые точки подмены, а новые модули
можно тестировать по отдельности.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any, Callable

from cache import (align_key, load_json, render_key, reset_stage,
                   resolve_output_path, save_json, song_cache_dir)
from config import CACHE_SCHEMA, PROJECT_ROOT, Settings
from downloader import Track
from lyrics_sync import (LyricsNotFoundError, align_with_fallback,
                         detect_language, ensure_reference_lyrics,
                         is_alignment_plausible, read_lrc)
from backgrounds import ensure_backgrounds
from separator import separate
from utils import (KaraokeError, probe_duration, resolve_device, setup_logging,
                   sha256_file, song_slug)
from video_builder import VideoSpec, build_video

_SOURCE_SUFFIXES = (".mp3", ".wav", ".flac", ".m4a")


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
        source=meta.get("source"),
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


def _default_transcribe(audio_path: Path, **kwargs):
    from lyrics.transcribe import transcribe_audio

    return transcribe_audio(audio_path, **kwargs)


class KaraokePipeline:
    """Оркестратор стадий с внедряемыми зависимостями (для тестов и CLI)."""

    def __init__(
        self,
        settings: Settings,
        *,
        logger: logging.Logger | None = None,
        download_track: Callable[..., Track] | None = None,
        ensure_reference_lyrics: Callable[..., Any] | None = None,
        separate: Callable[..., Any] | None = None,
        align_with_fallback: Callable[..., Path] | None = None,
        ensure_backgrounds: Callable[..., Any] | None = None,
        build_video: Callable[..., Path] | None = None,
        ensure_environment: Callable[[Settings], None] | None = None,
        transcribe_audio: Callable[..., Any] | None = None,
        setup_logging_fn: Callable[[bool], None] | None = None,
    ):
        self.settings = settings
        self.logger = logger or logging.getLogger("karaoke")
        # Значения по умолчанию импортируются из модулей; main передаёт свои
        # глобальные имена, чтобы monkeypatch в тестах продолжал работать.
        if download_track is None:
            from downloader import download_track as _download_track
            download_track = _download_track
        if ensure_reference_lyrics is None:
            ensure_reference_lyrics = globals()["ensure_reference_lyrics"]
        if separate is None:
            from separator import separate as _separate
            separate = _separate
        if align_with_fallback is None:
            align_with_fallback = globals()["align_with_fallback"]
        if ensure_backgrounds is None:
            from backgrounds import ensure_backgrounds as _ensure_backgrounds
            ensure_backgrounds = _ensure_backgrounds
        if build_video is None:
            from video_builder import build_video as _build_video
            build_video = _build_video
        self.download_track = download_track
        self.ensure_reference_lyrics = ensure_reference_lyrics
        self.separate = separate
        self.align_with_fallback = align_with_fallback
        self.ensure_backgrounds = ensure_backgrounds
        self.build_video = build_video
        self.ensure_environment = ensure_environment
        self.transcribe_audio = transcribe_audio or _default_transcribe
        self.setup_logging_fn = setup_logging_fn or setup_logging

    def run(self) -> Path:
        """Выполнить пайплайн из шести стадий и вернуть путь к готовому MP4."""
        settings = self.settings
        logger = self.logger
        self.setup_logging_fn(settings.verbose)
        if self.ensure_environment is not None:
            self.ensure_environment(settings)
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
                track = self.download_track(settings, song_dir, logger)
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
                track = self.download_track(settings, song_dir, logger)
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
                "source": getattr(track, "source", None),
            })
            save_json(song_dir / "download_info.json", {
                "title": track.title,
                "artist": track.artist,
                "duration": track.duration,
                "video_id": track.video_id,
                "webpage_url": track.webpage_url,
                "source_path": str(source),
                "source": getattr(track, "source", None),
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
        needs_transcription = False
        if not existing_text.strip():
            try:
                bundle = self.ensure_reference_lyrics(settings, track, song_dir)
            except LyricsNotFoundError as exc:
                if (
                    settings.lyrics_path is not None
                    or not getattr(settings, "fallback_transcribe", True)
                ):
                    raise
                needs_transcription = True
                meta["needs_transcription"] = True
                save_json(song_dir / "meta.json", meta)
                logger.warning(
                    "Текст не найден (%s) — распознаю его по вокалу после "
                    "разделения (Whisper)", exc.message,
                )
            else:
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
                meta.pop("needs_transcription", None)
        else:
            logger.info("[кэш] использую текст")
            meta.pop("needs_transcription", None)

        if needs_transcription:
            lang = settings.lang or meta.get("lang")
        else:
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
            self.separate(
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

        # 4/6 align (autolrc) или транскрипция Whisper (если текста не было)
        logger.info(
            "[4/6] Синхронизация текста (%s)",
            "Whisper-транскрипция" if needs_transcription else "autolrc",
        )
        lrc_path = song_dir / "lyrics.lrc"
        if needs_transcription:
            result = self.transcribe_audio(
                vocals,
                model_name=settings.whisper_model,
                device=device,
                language=settings.lang or meta.get("lang"),
                title=track.title,
                artist=track.artist,
            )
            lyrics_txt.write_text(result.text + "\n", encoding="utf-8")
            lrc_path.write_text(result.lrc, encoding="utf-8")
            lang = (
                result.language
                or settings.lang
                or meta.get("lang")
                or detect_language(result.text)
            )
            meta["lang"] = lang
            meta.pop("needs_transcription", None)
            a_key = align_key(
                lang, settings.whisper_model, device, True, lyrics_txt, vocals
            )
            meta["align_key"] = a_key
            save_json(song_dir / "lyrics_source.json", {
                "source": "transcribe",
                "record_id": None,
                "track_name": track.title,
                "artist_name": track.artist,
                "synced": True,
                "synced_lrc": None,
                "user_lyrics_path": None,
                "model": settings.whisper_model,
                "language": lang,
            })
            save_json(song_dir / "meta.json", meta)
            line_count = len(result.text.splitlines())
            logger.info("Текст распознан по вокалу: %d строк, язык %s", line_count, lang or "?")
            if not _valid_alignment(lrc_path, vocals):
                logger.warning(
                    "Тайминги распознавания выглядят ненадёжно — проверьте результат"
                )
        else:
            a_key = align_key(
                lang, settings.whisper_model, device, True, lyrics_txt, vocals
            )
            if not (
                lrc_path.exists()
                and meta.get("align_key") == a_key
                and _valid_alignment(lrc_path, vocals)
            ):
                synced = song_dir / "lyrics.synced.lrc"
                self.align_with_fallback(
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
        backgrounds = self.ensure_backgrounds(settings, logger)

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
        self.build_video(spec, logger)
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
