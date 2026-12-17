"""Модели, парсер LRC / Enhanced LRC и выравнивание autolrc для караоке-рендера."""

from __future__ import annotations

import json
import logging
import re
import shutil
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import requests
from rapidfuzz import fuzz

from config import LRCLIB_USER_AGENT
from separator import is_cuda_oom
from utils import (AlignmentError, KaraokeError, LyricsNotFoundError,
                   probe_duration, run_command)

if TYPE_CHECKING:
    from config import Settings
    from downloader import Track

TIMESTAMP_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")
WORD_RE = re.compile(r"<(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?>")
LINE_RE = re.compile(r"^((?:\[\d{1,3}:\d{2}(?:\.\d{1,3})?\])+)(.*)$")

_SQUARE_TAG_RE = re.compile(r"\[[^\[\]]*\]")
_ANGLE_TAG_RE = re.compile(r"<[^<>]*>")

# Запас для последней строки, если аудио короче её старта.
LAST_LINE_FALLBACK = 5.0

_HANGUL_RE = re.compile(r"[가-힯ᄀ-ᇿ㄰-㆏]")
_KANA_RE = re.compile(r"[぀-ゟ゠-ヿ]")
_HAN_RE = re.compile(r"[㐀-䶿一-鿿]")
_CYRILLIC_RE = re.compile(r"[Ѐ-ӿ]")
_LATIN_RE = re.compile(r"[A-Za-zÀ-ɏ]")


def detect_language(text: str) -> str:
    """Определить язык текста: ``ru`` / ``en`` / ``ko`` / ``ja`` / ``zh``.

    Порядок: хангыль → ``ko``, кана → ``ja``, хань → ``zh``;
    иначе сравниваем количество кириллических и латинских букв —
    кириллица не нулевая и не меньше латиницы → ``ru``,
    иначе ``latin > 0`` → ``en``, иначе ``en``.
    """
    if _HANGUL_RE.search(text):
        return "ko"
    if _KANA_RE.search(text):
        return "ja"
    if _HAN_RE.search(text):
        return "zh"
    cyrillic = len(_CYRILLIC_RE.findall(text))
    latin = len(_LATIN_RE.findall(text))
    if cyrillic > 0 and cyrillic >= latin:
        return "ru"
    return "en"


@dataclass(frozen=True)
class WordTiming:
    """Старт слова в секундах и его текст."""

    start: float
    text: str


@dataclass
class LyricsLine:
    """Строка лриксы: интервал, очищенный текст и посуловые тайминги."""

    start: float
    end: float
    text: str
    words: list[WordTiming] = field(default_factory=list)


def _ts_to_seconds(minutes: str, seconds: str, frac: str | None) -> float:
    """Конвертировать компоненты таймстампа в секунды.

    Дробная часть дополняется/обрезается до 3 знаков:
    ``"5" -> 0.5``, ``"50" -> 0.50``, ``"500" -> 0.500``.
    Считаем в миллисекундах, чтобы результат точно совпадал
    с литералами вида ``10.8``.
    """
    frac_ms = int(frac.ljust(3, "0")) if frac else 0
    total_ms = int(minutes) * 60_000 + int(seconds) * 1_000 + frac_ms
    return total_ms / 1000.0


def _parse_tail(tail: str) -> tuple[str, str | None, list[WordTiming]]:
    """Разобрать хвост строки после таймстампов.

    Возвращает ``(текст строки, префикс до первого тега, слова)``.
    Префикс — ``None``, если его нет или он состоит только из пробелов;
    он становится словом со стартом строки при сборке ``LyricsLine``.
    """
    matches = list(WORD_RE.finditer(tail))
    if not matches:
        return tail.strip(), None, []

    prefix = tail[: matches[0].start()]
    prefix_out = prefix if prefix.strip() else None

    words: list[WordTiming] = []
    for i, match in enumerate(matches):
        stop = matches[i + 1].start() if i + 1 < len(matches) else len(tail)
        chunk = tail[match.end() : stop]
        if not chunk:
            continue
        words.append(WordTiming(_ts_to_seconds(*match.groups()), chunk))

    text = (prefix or "") + "".join(word.text for word in words)
    return text.strip(), prefix_out, words


def parse_lrc(text: str, audio_duration: float) -> list[LyricsLine]:
    """Разобрать содержимое LRC-файла в отсортированные строки.

    Правила:
    - несколько таймстампов в начале дублируют текст строки;
    - метаданные (``[ti:...]`` и т.п.), пустой текст и битые
      таймстампы (секунды >= 60) пропускаются;
    - ``<mm:ss.xx>`` — посуловые тайминги (Enhanced LRC);
    - ``end`` следующей строки — старт текущей, у последней —
      ``audio_duration`` (если он не больше старта, ``start + 5``).
    """
    entries: list[tuple[float, str, list[WordTiming]]] = []

    for raw_line in text.splitlines():
        match = LINE_RE.match(raw_line.strip())
        if not match:
            continue

        starts: list[float] = []
        malformed = False
        for minutes, seconds, frac in TIMESTAMP_RE.findall(match.group(1)):
            if int(seconds) >= 60:
                malformed = True
                break
            starts.append(_ts_to_seconds(minutes, seconds, frac))
        if malformed or not starts:
            continue

        line_text, prefix, base_words = _parse_tail(match.group(2))
        if not line_text:
            continue

        for start in starts:
            words: list[WordTiming] = []
            if prefix is not None:
                words.append(WordTiming(start, prefix))
            words.extend(base_words)
            entries.append((start, line_text, words))

    entries.sort(key=lambda entry: entry[0])

    lines = [
        LyricsLine(start=start, end=0.0, text=line_text, words=words)
        for start, line_text, words in entries
    ]
    for index, line in enumerate(lines):
        if index + 1 < len(lines):
            line.end = lines[index + 1].start
        elif audio_duration > line.start:
            line.end = audio_duration
        else:
            line.end = line.start + LAST_LINE_FALLBACK
    return lines


def read_lrc(path: Path, audio_duration: float) -> list[LyricsLine]:
    """Прочитать LRC-файл (UTF-8, байты с ошибками заменяются) и разобрать."""
    return parse_lrc(path.read_text(encoding="utf-8", errors="replace"), audio_duration)


def strip_lrc_tags(text: str) -> str:
    """Оставить только текст: убрать квадратные ``[..]`` и угловые ``<..>`` теги."""
    without_angles = _ANGLE_TAG_RE.sub("", text)
    return _SQUARE_TAG_RE.sub("", without_angles).strip()


# --- LRCLIB -----------------------------------------------------------------

LRCLIB_API_URL = "https://lrclib.net/api/search"
LRCLIB_GET_URL = "https://lrclib.net/api/get"
LRCLIB_TIMEOUT = 20
LRCLIB_GET_TIMEOUT = 10
LRCLIB_Q_TIMEOUT = 8
LRCLIB_ATTEMPTS = 3
LRCLIB_BACKOFF_SECONDS = 1.0
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
log = logging.getLogger("karaoke")
# Допуск совпадения длительности записи с длительностью аудио.
LRCLIB_DURATION_TOLERANCE = 10.0


def _lrclib_request(http, url: str, params: dict, headers: dict, *,
                    attempts: int = LRCLIB_ATTEMPTS,
                    timeout: float = LRCLIB_TIMEOUT):
    """GET к LRCLIB с повторами при сетевых сбоях и временных 5xx/429."""
    for attempt in range(1, attempts + 1):
        try:
            response = http.get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            if attempt >= attempts:
                raise
            delay = LRCLIB_BACKOFF_SECONDS * attempt
            log.warning(
                "LRCLIB: сбой сети (%s), повтор %d/%d через %.0f с",
                exc, attempt + 1, attempts, delay,
            )
            time.sleep(delay)
            continue
        if response.status_code in _RETRYABLE_STATUSES and attempt < attempts:
            delay = LRCLIB_BACKOFF_SECONDS * attempt
            log.warning(
                "LRCLIB: HTTP %s, повтор %d/%d через %.0f с",
                response.status_code, attempt + 1, attempts, delay,
            )
            time.sleep(delay)
            continue
        return response
    raise RuntimeError("LRCLIB: цикл повторов завершился без ответа")  # pragma: no cover


def _lrclib_get_record(http, title: str, artist: str, duration: float,
                       headers: dict) -> LrclibRecord | None:
    """Быстрый путь: /api/get по названию+артисту+длительности (одна запись).

    Ответ маленький и приходит стабильно; тяжёлый /api/search (много записей
    с текстами) периодически зависает на середине отдачи. Любая неудача или
    404 здесь означают «попробовать обычный поиск».
    """
    params = {
        "track_name": title,
        "artist_name": artist,
        "duration": round(float(duration), 2),
    }
    try:
        response = _lrclib_request(
            http, LRCLIB_GET_URL, params, headers,
            attempts=1, timeout=LRCLIB_GET_TIMEOUT,
        )
    except requests.RequestException as exc:
        log.warning("LRCLIB /api/get не ответил (%s), ищу через /api/search", exc)
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict) or not payload.get("id"):
        return None
    record = parse_lrclib_record(payload)
    if record.instrumental:
        return None
    if not (record.plain_lyrics.strip() or record.synced_lyrics.strip()):
        return None
    return record


@dataclass(frozen=True)
class LrclibRecord:
    """Одна запись из ответа LRCLIB /api/search."""

    id: int
    track_name: str
    artist_name: str
    duration: float | None
    plain_lyrics: str
    synced_lyrics: str
    instrumental: bool


def parse_lrclib_record(raw: dict) -> LrclibRecord:
    """Собрать `LrclibRecord` из сырых полей API (отсутствующие строки → ``""``)."""
    duration = raw.get("duration")
    return LrclibRecord(
        id=int(raw.get("id") or 0),
        track_name=str(raw.get("trackName") or ""),
        artist_name=str(raw.get("artistName") or ""),
        duration=float(duration) if duration is not None else None,
        plain_lyrics=str(raw.get("plainLyrics") or ""),
        synced_lyrics=str(raw.get("syncedLyrics") or ""),
        instrumental=bool(raw.get("instrumental")),
    )


def pick_lrclib_record(
    records: Sequence[LrclibRecord],
    duration: float | None,
    title: str,
    artist: str | None,
) -> LrclibRecord | None:
    """Выбрать лучшую запись: инструменталы отбрасываются, затем близость
    длительности (допуск 10 с), потом суммарное сходство названия и артиста.

    Если длительность неизвестна (у нас или у записи), она не учитывается —
    остаётся только сходство.
    """
    candidates = [record for record in records if not record.instrumental]
    if not candidates:
        return None

    def sort_key(record: LrclibRecord) -> tuple[int, float, float]:
        if duration is None or record.duration is None:
            close = True
            delta = 0.0
        else:
            delta = abs(record.duration - duration)
            close = delta <= LRCLIB_DURATION_TOLERANCE
        similarity = fuzz.token_set_ratio(title, record.track_name)
        if artist:
            similarity += fuzz.token_set_ratio(artist, record.artist_name)
        return (0 if close else 1, delta, -similarity)

    return min(candidates, key=sort_key)


def record_reference_text(record: LrclibRecord) -> str:
    """Эталонный текст записи: обычные лриксы, иначе текст из синхронизированных."""
    text = record.plain_lyrics.strip()
    if not text:
        text = strip_lrc_tags(record.synced_lyrics)
    if not text:
        raise LyricsNotFoundError(
            "текст",
            "в записи LRCLIB нет текста",
            hint="передайте --lyrics путь/к/тексту.txt",
        )
    return text


def fetch_lrclib(
    title: str,
    artist: str | None,
    duration: float | None,
    session: requests.Session | None = None,
) -> LrclibRecord:
    """Найти запись песни в LRCLIB и вернуть лучшую (или `LyricsNotFoundError`).

    С ``artist`` ищем по паре ``track_name``+``artist_name``; без него — по
    свободному ``q``, а если он не дал результата или завис — запасной запрос
    по ``track_name``. Сетевые сбои и временные 5xx/429 повторяются с паузой.
    """
    http = session or requests.Session()
    headers = {"User-Agent": LRCLIB_USER_AGENT}

    if artist and duration is not None:
        direct = _lrclib_get_record(http, title, artist, duration, headers)
        if direct is not None:
            return direct

    searches: list[tuple[dict, int, float]] = []
    if artist:
        searches.append(
            ({"track_name": title, "artist_name": artist},
             LRCLIB_ATTEMPTS, LRCLIB_TIMEOUT)
        )
    else:
        searches.append(({"q": title}, 1, LRCLIB_Q_TIMEOUT))
        if title.strip():
            searches.append(
                ({"track_name": title}, LRCLIB_ATTEMPTS, LRCLIB_TIMEOUT)
            )

    hint_network = (
        "проверьте сеть и повторите запуск или укажите свой текст "
        "(--lyrics файл / «Свои материалы» в приложении)"
    )
    hint_later = (
        "попробуйте позже или укажите свой текст "
        "(--lyrics файл / «Свои материалы» в приложении)"
    )
    last_error: LyricsNotFoundError | None = None

    for index, (params, attempts, timeout) in enumerate(searches):
        is_last = index == len(searches) - 1
        try:
            response = _lrclib_request(
                http, LRCLIB_API_URL, params, headers,
                attempts=attempts, timeout=timeout,
            )
        except requests.RequestException as exc:
            error = LyricsNotFoundError(
                "текст",
                f"не удалось обратиться к LRCLIB: {exc}",
                hint=hint_network,
            )
            if is_last:
                raise error from exc
            log.warning(
                "LRCLIB: запрос %s не удался (%s), пробую иначе", params, exc
            )
            last_error = error
            continue

        if response.status_code != 200:
            error = LyricsNotFoundError(
                "текст",
                f"LRCLIB ответил кодом {response.status_code}",
                hint=hint_later,
            )
            if is_last:
                raise error
            last_error = error
            continue

        try:
            payload = response.json()
        except ValueError as exc:
            error = LyricsNotFoundError(
                "текст",
                "LRCLIB вернул некорректный ответ",
                hint=hint_later,
            )
            if is_last:
                raise error from exc
            last_error = error
            continue

        raw_records = payload if isinstance(payload, list) else []
        records = [parse_lrclib_record(item) for item in raw_records]
        record = pick_lrclib_record(records, duration, title, artist)
        if record is not None:
            return record
        last_error = LyricsNotFoundError(
            "текст",
            f"LRCLIB не нашёл «{title}»",
            hint=(
                "уточните название/артиста или укажите свой текст "
                "(--lyrics файл / «Свои материалы» в приложении)"
            ),
        )

    assert last_error is not None
    raise last_error


@dataclass
class LyricsBundle:
    """Эталонный текст песни и, если есть, готовые синхронизированные LRC."""

    text: str
    synced_lrc: str | None
    source: str  # "user" | "lrclib"
    record_id: int | None = None
    track_name: str | None = None
    artist_name: str | None = None


def ensure_reference_lyrics(settings: Settings, track: Track, song_dir: Path,
                            session: requests.Session | None = None) -> LyricsBundle:
    """Взять текст из ``--lyrics`` или найти подходящую запись в LRCLIB."""
    if settings.lyrics_path:
        raw = Path(settings.lyrics_path).read_text(encoding="utf-8", errors="replace")
        synced = raw if Path(settings.lyrics_path).suffix.lower() == ".lrc" else None
        text = strip_lrc_tags(raw) if synced else raw
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            raise LyricsNotFoundError(
                "текст",
                f"файл {settings.lyrics_path} пуст",
                hint="заполните файл текстом песни",
            )
        return LyricsBundle("\n".join(lines), synced, "user")
    record = fetch_lrclib(track.title, track.artist, track.duration, session=session)
    text = record_reference_text(record)
    return LyricsBundle(
        text,
        record.synced_lyrics or None,
        "lrclib",
        record.id,
        record.track_name,
        record.artist_name,
    )


# --- Выравнивание autolrc -----------------------------------------------------

STAGE = "выравнивание"

_HINT_ALIGN = (
    "попробуйте --whisper-model medium, проверьте --lyrics "
    "или запустите с --device cpu"
)
_HINT_EMPTY_LRC = "проверьте --lyrics: autolrc не нашёл строк с таймингами"
_WARNING_SYNCED_FALLBACK = "использую готовый synced LRC, тайминги могут не совпадать"
_WARNING_FULL_MIX_RETRY = "Выравнивание по вокалу недостоверно (%s); повторяю по полному миксу"
_MIN_LINE_DURATION = 0.2
_MIN_LINE_GAP = 0.25


def is_alignment_plausible(lines: Sequence[LyricsLine]) -> bool:
    """Отсеять заведомо битые тайминги: строки, схлопнутые в одну точку."""
    if not lines:
        return False
    for index, line in enumerate(lines):
        if len(line.text.split()) < 2:
            continue
        if line.end - line.start < _MIN_LINE_DURATION:
            return False
        if index + 1 < len(lines) and lines[index + 1].start - line.start < _MIN_LINE_GAP:
            return False
    return True


@dataclass(frozen=True)
class AlignmentReport:
    """Сводка JSON-отчёта autolrc (``--json-report``)."""

    average_confidence: float | None
    resolved_lines: int
    unresolved_lines: int


def build_autolrc_command(audio: Path, lyrics_txt: Path, output_lrc: Path, *,
                          title: str, artist: str | None, lang: str,
                          model: str, device: str) -> list[str]:
    """Собрать команду ``python -m autolrc align ...`` для запуска subprocess."""
    cmd = [
        sys.executable,
        "-m",
        "autolrc",
        "align",
        "--audio",
        str(audio),
        "--lyrics",
        str(lyrics_txt),
        "--output",
        str(output_lrc),
        "--title",
        title,
    ]
    if artist is not None:
        cmd += ["--artist", artist]
    cmd += ["--lang", lang, "--model", model, "--device", device,
            "--enhanced-lrc", "--json-report"]
    return cmd


def read_alignment_report(path: Path) -> AlignmentReport | None:
    """Прочитать отчёт autolrc; нет файла / битый JSON / не объект → ``None``."""
    source = Path(path)
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        confidence = data.get("average_confidence")
        return AlignmentReport(
            average_confidence=float(confidence) if confidence is not None else None,
            resolved_lines=int(data.get("resolved_line_count") or 0),
            unresolved_lines=int(data.get("unresolved_line_count") or 0),
        )
    except (TypeError, ValueError):
        return None


def align_lyrics(audio: Path, lyrics_txt: Path, out_dir: Path, *,
                 title: str, artist: str | None, lang: str, model: str,
                 device: str, project_root: Path, logger: logging.Logger,
                 runner=run_command) -> tuple[Path, AlignmentReport | None]:
    """Выровнять текст по аудио через autolrc; вернуть ``(LRC, отчёт)``.

    Нехватка памяти CUDA повторяется один раз на CPU; любая другая ошибка —
    `AlignmentError` с подсказками. После запуска LRC проверяется: файл есть
    и содержит хотя бы одну строку, иначе `AlignmentError`. Низкая
    уверенность (< 0.5) — предупреждение, но успех.
    """
    audio = Path(audio)
    lyrics_txt = Path(lyrics_txt)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    output_lrc = out_dir / "lyrics.lrc"

    attempt_device = device
    while True:
        cmd = build_autolrc_command(
            audio, lyrics_txt, output_lrc,
            title=title, artist=artist, lang=lang, model=model, device=attempt_device,
        )
        try:
            runner(cmd, stage=STAGE, cwd=Path(project_root))
            break
        except KaraokeError as exc:
            if attempt_device != "cpu" and is_cuda_oom(exc.output):
                if logger is not None:
                    logger.warning(
                        "Не хватает памяти CUDA, повторяю выравнивание на CPU...",
                    )
                attempt_device = "cpu"
                continue
            raise AlignmentError(
                STAGE,
                f"autolrc не смог выровнять текст: {exc.message}",
                hint=_HINT_ALIGN,
            ) from exc

    report = read_alignment_report(output_lrc.with_suffix(".json"))
    try:
        duration = probe_duration(audio)
    except KaraokeError:
        duration = 10**9
    try:
        lines = read_lrc(output_lrc, duration) if output_lrc.is_file() else []
    except OSError:
        lines = []
    if not lines:
        raise AlignmentError(STAGE, "autolrc не создал LRC с таймингами",
                             hint=_HINT_EMPTY_LRC)
    if not is_alignment_plausible(lines):
        raise AlignmentError(
            STAGE,
            "autolrc выдал недостоверные тайминги (строки схлопнуты)",
            hint=_HINT_ALIGN,
        )
    if (report is not None and report.average_confidence is not None
            and report.average_confidence < 0.5):
        if logger is not None:
            logger.warning(
                "Низкая уверенность выравнивания: %.2f < 0.50; проверьте текст",
                report.average_confidence,
            )
    return output_lrc, report


def align_with_fallback(audio: Path, lyrics_txt: Path, out_dir: Path, *,
                        title: str, artist: str | None, lang: str, model: str,
                        device: str, project_root: Path,
                        synced_lrc: Path | None, logger: logging.Logger,
                        runner=run_command,
                        fallback_audio: Path | None = None) -> Path:
    """Выровнять текст; при сбое скопировать готовый synced LRC, иначе ошибка.

    Если вокал-стем дал недостоверное выравнивание (или ошибку), а передан
    ``fallback_audio`` (полный микс), пробуем выровнять по нему. При
    синхронизированных лриксях (LRCLIB) их копия ложится в
    ``out_dir/lyrics.lrc`` с предупреждением о возможном расхождении
    таймингов; без пригодного synced LRC — `AlignmentError`.
    """
    try:
        output_lrc, _report = align_lyrics(
            audio, lyrics_txt, out_dir,
            title=title, artist=artist, lang=lang, model=model, device=device,
            project_root=project_root, logger=logger, runner=runner,
        )
    except KaraokeError as exc:
        primary_exc = exc
        alt = Path(fallback_audio) if fallback_audio is not None else None
        if alt is not None and alt.is_file() and alt.resolve() != Path(audio).resolve():
            if logger is not None:
                logger.warning(_WARNING_FULL_MIX_RETRY, exc.message)
            try:
                output_lrc, _report = align_lyrics(
                    alt, lyrics_txt, out_dir,
                    title=title, artist=artist, lang=lang, model=model, device=device,
                    project_root=project_root, logger=logger, runner=runner,
                )
                return output_lrc
            except KaraokeError as alt_exc:
                primary_exc = alt_exc
        exc = primary_exc
        synced = Path(synced_lrc) if synced_lrc is not None else None
        if synced is not None and synced.is_file():
            try:
                lines = read_lrc(synced, 10**9)
            except OSError:
                lines = []
            if lines:
                target_dir = Path(out_dir)
                target_dir.mkdir(parents=True, exist_ok=True)
                target = target_dir / "lyrics.lrc"
                shutil.copy2(synced, target)
                if logger is not None:
                    logger.warning(_WARNING_SYNCED_FALLBACK)
                return target
        if isinstance(exc, AlignmentError):
            raise
        raise AlignmentError(exc.stage, exc.message, hint=exc.hint) from exc
    return output_lrc
