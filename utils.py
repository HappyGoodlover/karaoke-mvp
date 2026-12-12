"""Общие утилиты: ошибки, логирование, запуск процессов, кэш-ключи, ffmpeg."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import unicodedata
from pathlib import Path

import imageio_ffmpeg
import mutagen
from slugify import slugify

log = logging.getLogger("karaoke")


class KaraokeError(Exception):
    """Ошибка пайплайна: этап, человекочитаемое сообщение и подсказка."""

    stage: str
    message: str
    hint: str | None
    output: str

    def __init__(self, stage: str, message: str, hint: str | None = None) -> None:
        self.stage = stage
        self.message = message
        self.hint = hint
        self.output = ""
        text = f"{message} (этап: {stage})"
        if hint:
            text += f"\nПодсказка: {hint}"
        super().__init__(text)


class DownloadError(KaraokeError):
    """Не удалось скачать аудио или обложку."""


class SeparationError(KaraokeError):
    """Не удалось разделить вокал и инструментал."""


class LyricsNotFoundError(KaraokeError):
    """Текст песни не найден."""


class AlignmentError(KaraokeError):
    """Не удалось выровнять текст по аудио."""


class BackgroundError(KaraokeError):
    """Не удалось получить фоновое изображение/видео."""


class RenderError(KaraokeError):
    """Не удалось отрендерить видео."""


class SetupError(KaraokeError):
    """Проблема с окружением: зависимости, GPU, ffmpeg."""


def normalize_text(value: str) -> str:
    """Привести строку к сравнимому виду: NFKC, casefold, одиночные пробелы."""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(normalized.split())


def song_slug(title: str, artist: str | None) -> str:
    """Короткий безопасный слаг для имён файлов: `artist-title`."""
    source = f"{artist} {title}" if artist else title
    result = slugify(source, lowercase=True, max_length=80)
    return result or "song"


def cache_key(song: str, artist: str | None) -> str:
    """Стабильный короткий ключ кэша для пары исполнитель/название."""
    payload = f"{normalize_text(artist or '')}|{normalize_text(song)}"
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:8]


def sha256_text(value: str) -> str:
    """SHA-256 от UTF-8 представления строки."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    """SHA-256 содержимого файла (чтение блоками по 1 МБ)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def setup_logging(verbose: bool) -> None:
    """Настроить консольное логирование один раз за запуск."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        force=True,
    )


def run_command(
    cmd: list[str],
    *,
    stage: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    hint: str | None = None,
    verbose: bool = False,
    timeout: int | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Запустить внешнюю команду, завернув сбой в `KaraokeError` с выводом."""
    if verbose:
        log.debug("$ %s", subprocess.list2cmdline(cmd))
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise KaraokeError(stage, f"команда не найдена: {cmd[0]}", hint) from exc
    except subprocess.TimeoutExpired as exc:
        error = KaraokeError(stage, f"команда не уложилась в {timeout} с", hint)
        error.output = _as_text(exc.stdout) + _as_text(exc.stderr)
        raise error from exc

    if completed.returncode != 0 and check:
        error = KaraokeError(stage, f"команда завершилась с кодом {completed.returncode}", hint)
        error.output = (completed.stdout or "") + (completed.stderr or "")
        tail = "\n".join(error.output.strip().splitlines()[-30:])
        log.error("Сбой на этапе «%s» (код %s):\n%s", stage, completed.returncode, tail)
        raise error
    return completed


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else value


def ensure_ffmpeg(project_root: Path) -> Path:
    """Найти ffmpeg в PATH или положить шим из imageio-ffmpeg в `<project>/.bin`."""
    found = shutil.which("ffmpeg")
    if found:
        return Path(found)

    shim_dir = Path(project_root) / ".bin"
    shim = shim_dir / "ffmpeg.exe"
    if not shim.exists():
        shim_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(imageio_ffmpeg.get_ffmpeg_exe(), shim)

    path_value = os.environ.get("PATH", "")
    if str(shim_dir) not in path_value.split(os.pathsep):
        os.environ["PATH"] = str(shim_dir) + os.pathsep + path_value
    return shim


def probe_duration(path: Path) -> float:
    """Длительность аудиофайла в секундах (через mutagen)."""
    source = Path(path)
    if not source.is_file():
        raise KaraokeError("аудио", f"файл не найден: {source}")
    try:
        audio = mutagen.File(str(source))
    except Exception as exc:  # noqa: BLE001 — mutagen сыплет разными типами
        raise KaraokeError("аудио", f"не удалось прочитать файл: {source.name}") from exc
    duration = getattr(getattr(audio, "info", None), "length", None)
    if not duration or duration <= 0:
        raise KaraokeError("аудио", f"не удалось определить длительность: {source.name}")
    return float(duration)


def cuda_available() -> bool:
    """Доступна ли CUDA (torch импортируется лениво)."""
    try:
        import torch  # noqa: PLC0415 — тяжёлый импорт только по требованию
    except Exception:  # noqa: BLE001 — torch может отсутствовать или падать
        return False
    try:
        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001
        return False


def resolve_device(requested: str) -> str:
    """Привести `--device` к фактическому устройству: `cuda` или `cpu`."""
    value = (requested or "auto").strip().lower()
    if value == "cpu":
        return "cpu"
    if value == "auto":
        return "cuda" if cuda_available() else "cpu"
    if value == "cuda":
        if not cuda_available():
            raise SetupError(
                "устройство",
                "CUDA недоступна, но запрошен --device cuda",
                "Установите CPU-сборку PyTorch или запустите без --device cuda.",
            )
        return "cuda"
    raise ValueError(f"неизвестное устройство {requested!r}; допустимо: auto, cuda, cpu")
