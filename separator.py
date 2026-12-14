"""Разделение трека на вокал и инструментал через Demucs (two-stems)."""

from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path

# Каноническое исключение этапа «разделение» определено в utils;
# здесь оно реэкспортируется, тесты и main.py импортируют его из separator.
from utils import KaraokeError, SeparationError, probe_duration, run_command

STAGE = "разделение"

_DEFAULT_CUDA_MODEL = "htdemucs_ft"
_DEFAULT_CPU_MODEL = "htdemucs"

# Последние строки вывода Demucs в сообщении об ошибке.
_TAIL_LINES = 30

_HINT_CHECK_OUTPUT = (
    "проверьте вывод Demucs выше; при нехватке памяти попробуйте --device cpu"
)
_HINT_CPU = (
    "попробуйте --device cpu: разделение медленнее, но требует меньше памяти"
)
_HINT_STEMS = (
    "перезапустите разделение; при повторной ошибке проверьте место на диске"
)


def choose_demucs_model(requested: str | None, device: str) -> str:
    """Выбрать модель Demucs: явная как есть, иначе `htdemucs_ft` (CUDA) / `htdemucs` (CPU)."""
    if requested:
        return requested
    return _DEFAULT_CUDA_MODEL if device == "cuda" else _DEFAULT_CPU_MODEL


def build_demucs_command(source: Path, out_dir: Path, model: str, device: str,
                         segment: int | None = None) -> list[str]:
    """Собрать команду `python -m demucs --two-stems=vocals ...` для запуска subprocess."""
    cmd = [
        sys.executable,
        "-m",
        "demucs",
        "--two-stems=vocals",
        "-n",
        model,
        "-d",
        device,
        "--out",
        str(out_dir),
    ]
    if segment is not None:
        cmd += ["--segment", str(segment)]
    cmd.append(str(source))
    return cmd


def is_cuda_oom(text: str) -> bool:
    """Похоже ли сообщение на нехватку памяти CUDA (для fallback на CPU)."""
    return "out of memory" in text.lower() or "OutOfMemoryError" in text


def validate_stems(vocals: Path, instrumental: Path) -> None:
    """Проверить, что оба стема существуют, непустые и читаются как аудио."""
    for path in (Path(vocals), Path(instrumental)):
        if not path.is_file():
            raise SeparationError(STAGE, f"не найден стем: {path.name}", _HINT_STEMS)
        if path.stat().st_size == 0:
            raise SeparationError(STAGE, f"пустой стем: {path.name}", _HINT_STEMS)

    for path in (Path(vocals), Path(instrumental)):
        try:
            duration = probe_duration(path)
        except KaraokeError as exc:
            raise SeparationError(
                STAGE, f"не удалось прочитать стем: {path.name}", _HINT_STEMS
            ) from exc
        if duration <= 0:
            raise SeparationError(
                STAGE, f"стем без звука: {path.name}", _HINT_STEMS
            )


def _tail(text: str, lines: int = _TAIL_LINES) -> str:
    """Последние `lines` строк вывода Demucs для сообщения об ошибке."""
    return "\n".join((text or "").strip().splitlines()[-lines:])


def _weights_cached(model_name: str) -> bool:
    """Скачаны ли веса модели Demucs в кэше torch hub."""
    torch_home = os.environ.get("TORCH_HOME") or str(Path.home() / ".cache" / "torch")
    checkpoints = Path(torch_home) / "hub" / "checkpoints"
    try:
        return any(model_name in entry.name for entry in checkpoints.glob("*.pth"))
    except OSError:  # noqa: BLE001 — недоступный кэш не должен ронять пайплайн
        return False


def _attempt_output(runner, cmd: list[str], project_root: Path,
                    extra_env: dict[str, str]) -> tuple[bool, int | None, str]:
    """Одна попытка Demucs: (успех, код выхода, объединённый вывод)."""
    try:
        completed = runner(
            cmd,
            stage=STAGE,
            cwd=project_root,
            env={**os.environ, **extra_env},
            check=False,
        )
    except KaraokeError as exc:  # runner бросает при FileNotFoundError/timeout
        return False, None, exc.output or str(exc)
    output = (completed.stdout or "") + (completed.stderr or "")
    return completed.returncode == 0, completed.returncode, output


def separate(source: Path, song_dir: Path, *, device: str, model: str | None,
             project_root: Path, logger: logging.Logger,
             runner=run_command) -> tuple[Path, Path]:
    """Разделить трек на `vocals.wav` и `instrumental.wav` в каталоге песни.

    Попытки: устройство → CUDA с `--segment 7` и отключённым кэшем памяти → CPU.
    OOM на CUDA уходит на следующую попытку; любая другая ошибка — `SeparationError`.
    """
    source = Path(source)
    song_dir = Path(song_dir)
    model_name = choose_demucs_model(model, device)
    out_dir = song_dir / "demucs"

    attempts: list[tuple[str, int | None, dict[str, str]]] = [(device, None, {})]
    if device == "cuda":
        attempts.append((device, 7, {"PYTORCH_NO_CUDA_MEMORY_CACHING": "1"}))
    if device != "cpu":
        attempts.append(("cpu", None, {}))

    if logger is not None and not _weights_cached(model_name):
        logger.warning(
            "Веса Demucs (%s) ещё не скачаны: первый запуск загрузит их из сети.",
            model_name,
        )

    last_output = ""
    for index, (attempt_device, segment, extra_env) in enumerate(attempts):
        if index and logger is not None:
            logger.info(
                "Повторная попытка разделения: %s, попытка %d/%d",
                attempt_device, index + 1, len(attempts),
            )
        cmd = build_demucs_command(source, out_dir, model_name, attempt_device, segment)
        ok, code, output = _attempt_output(runner, cmd, project_root, extra_env)
        if ok:
            break
        last_output = output
        if is_cuda_oom(output) and index + 1 < len(attempts):
            if logger is not None:
                logger.warning(
                    "Не хватает памяти CUDA, пробую %s (попытка %d/%d)...",
                    attempts[index + 1][0], index + 2, len(attempts),
                )
            continue
        if is_cuda_oom(output):
            raise SeparationError(
                STAGE,
                f"Demucs не хватает памяти на всех попытках:\n{_tail(output)}",
                _HINT_CPU if device == "cuda" else _HINT_CHECK_OUTPUT,
            )
        raise SeparationError(
            STAGE,
            f"Demucs завершился с кодом {code}:\n{_tail(output) or 'вывод пуст'}",
            _HINT_CHECK_OUTPUT,
        )
    else:
        raise SeparationError(
            STAGE,
            f"Demucs не удалось запустить:\n{_tail(last_output)}",
            _HINT_CPU,
        )

    stem_dir = out_dir / model_name / source.stem
    vocals_source = stem_dir / "vocals.wav"
    instrumental_source = stem_dir / "no_vocals.wav"
    for path in (vocals_source, instrumental_source):
        if not path.is_file():
            raise SeparationError(
                STAGE, f"Demucs не создал стем: {path.name}", _HINT_STEMS
            )

    vocals = song_dir / "vocals.wav"
    instrumental = song_dir / "instrumental.wav"
    song_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(vocals_source, vocals)
    shutil.copy2(instrumental_source, instrumental)

    validate_stems(vocals, instrumental)
    return vocals, instrumental
