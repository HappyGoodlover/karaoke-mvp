# Karaoke MVP — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** CLI-инструмент, который по названию песни собирает MP4-караоке: инструментал Demucs, синхронизированный текст autolrc, жанровый фон и пословную подсветку.

**Architecture:** Линейный пайплайн из шести стадий (`download → lyrics → separate → align → backgrounds → render`) с файловым кэшем и ключами стадий. Каждый модуль отвечает за один этап, оркестрация — в `main.py`, внешние инструменты вызываются через `sys.executable -m ...`.

**Tech Stack:** Python 3.12, yt-dlp, Demucs 4.1, autolrc-tools 0.3.2 + stable-ts, LRCLIB API, MoviePy 2.2 + Pillow, pytest.

**Spec:** `F:\Users\happy\Documents\karaoke-mvp\docs\superpowers\specs\2026-12-12-karaoke-mvp-design.md`

## Общие правила

- Рабочая папка: `F:\Users\happy\Documents\karaoke-mvp`; Windows 11, PowerShell, Python 3.12.10.
- Сообщения пользователю, README и тестовые подписи — по-русски; имена модулей, функций и ключей — по-английски.
- Зависимости ставятся из `requirements.txt`; `torch`/`torchaudio` — **отдельно** с индексом CUDA или CPU, не через `requirements.txt`.
- Жанры ровно: `pop`, `dance`, `rock`, `metal`, `rap`, `ballad`, `chill`. Разрешения: `1080p` = 1920×1080, `720p` = 1280×720; fps = 30.
- Все внешние CLI — `[sys.executable, "-m", "<module>", ...]`, никаких голых `demucs`/`autolrc` из PATH.
- Unit-тесты не ходят в сеть, не запускают Demucs/Whisper и не требуют CUDA. Сеть и модели — только в тестах с маркером `network`/`slow` и в ручной приёмке.
- Каждый тест пишется до реализации, запускается и падает по ожидаемой причине; после реализации — зелёный.
- Коммит после каждой задачи; сообщение вида `feat: ...` / `test: ...` / `docs: ...`.

---

## Task 1. Каркас проекта, конфиг и утилиты

**Files:**
- Create: `.gitignore`, `requirements.txt`, `.env.example`, `pytest.ini`
- Create: `config.py`, `utils.py`
- Create: `tests/test_config.py`, `tests/test_utils.py`

**Interfaces:**

```python
# config.py
PROJECT_ROOT: Path
GENRES: tuple[str, ...]
RESOLUTIONS: dict[str, tuple[int, int]]       # {"1080p": (1920, 1080), "720p": (1280, 720)}
CACHE_SCHEMA = 1
RENDERER_VERSION = "1"
AUTOLRC_VERSION = "0.3.2"
LRCLIB_USER_AGENT = "KaraokeMVP/0.1 (local app)"

@dataclass(frozen=True)
class GenreStyle:
    queries: tuple[str, str, str]
    palette: tuple[str, str, str]
    accent: str

GENRE_STYLES: dict[str, GenreStyle]

@dataclass
class Settings:
    song: str
    artist: str | None = None
    genre: str = "pop"
    lang: str | None = None
    lyrics_path: Path | None = None
    audio_path: Path | None = None
    output_dir: Path = PROJECT_ROOT / "output"
    output_path: Path | None = None          # --output, явный файл
    resolution: str = "1080p"
    whisper_model: str = "small"
    demucs_model: str | None = None          # None = auto
    device: str = "auto"
    unsplash_key: str | None = None
    cookies_from_browser: str | None = None
    force: bool = False
    force_stage: str | None = None
    verbose: bool = False
    cache_dir: Path = PROJECT_ROOT / "cache"
    fps: int = 30

    @property
    def size(self) -> tuple[int, int]: ...   # RESOLUTIONS[self.resolution]

def load_env() -> None: ...                  # python-dotenv, PROJECT_ROOT / ".env"

# utils.py
class KaraokeError(Exception):
    stage: str
    message: str
    hint: str | None
    output: str                              # stdout+stderr последнего subprocess
class DownloadError(KaraokeError): ...
class SeparationError(KaraokeError): ...
class LyricsNotFoundError(KaraokeError): ...
class AlignmentError(KaraokeError): ...
class BackgroundError(KaraokeError): ...
class RenderError(KaraokeError): ...
class SetupError(KaraokeError): ...

def normalize_text(value: str) -> str
def song_slug(title: str, artist: str | None) -> str
def cache_key(song: str, artist: str | None) -> str          # sha1(...)[:8]
def sha256_text(value: str) -> str
def sha256_file(path: Path) -> str
def setup_logging(verbose: bool) -> None
def run_command(cmd: list[str], *, stage: str, cwd: Path | None = None,
                env: dict[str, str] | None = None, hint: str | None = None,
                verbose: bool = False, timeout: int | None = None,
                check: bool = True) -> subprocess.CompletedProcess[str]
def ensure_ffmpeg(project_root: Path) -> Path
def probe_duration(path: Path) -> float
def cuda_available() -> bool
def resolve_device(requested: str) -> str                    # "auto"|"cuda"|"cpu" -> "cuda"|"cpu"
```

- [ ] **Step 1: Создать репозиторий и файлы**

```powershell
cd F:\Users\happy\Documents\karaoke-mvp
git init
```

`.gitignore`:

```text
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
.env
.bin/
cache/
output/
*.part.mp4
```

`pytest.ini`:

```ini
[pytest]
testpaths = tests
markers =
    network: требует сети
    slow: долгий тест (рендер/модели)
```

`.env.example`:

```text
# Необязательно. Ключ Unsplash: https://unsplash.com/developers
UNSPLASH_ACCESS_KEY=
```

`requirements.txt` — ровно:

```text
yt-dlp[default]>=2026.12.6
demucs==4.1.0
autolrc-tools==0.3.2
stable-ts>=2.19.1
rapidfuzz>=3.9
tqdm>=4.66
moviepy==2.2.1
Pillow>=11,<12
numpy>=1.26
requests>=2.32
python-slugify>=8.0
mutagen>=1.47
python-dotenv>=1.0
imageio-ffmpeg>=0.6
pytest>=8
```

- [ ] **Step 2: Написать падающие тесты конфига**

`tests/test_config.py`:

```python
from config import GENRES, GENRE_STYLES, RESOLUTIONS, PROJECT_ROOT, Settings

def test_all_genres_have_style():
    assert set(GENRE_STYLES) == set(GENRES)
    for style in GENRE_STYLES.values():
        assert len(style.queries) == 3
        assert len(style.palette) == 3
        assert all(q.strip() for q in style.queries)
        assert all(c.startswith("#") and len(c) == 7 for c in style.palette)
        assert style.accent.startswith("#") and len(style.accent) == 7

def test_resolution_mapping():
    assert Settings(song="x", resolution="1080p").size == (1920, 1080)
    assert Settings(song="x", resolution="720p").size == (1280, 720)

def test_default_paths_are_under_project_root():
    s = Settings(song="x")
    assert s.cache_dir == PROJECT_ROOT / "cache"
    assert s.output_dir == PROJECT_ROOT / "output"
```

- [ ] **Step 3: Запустить тесты — должны упасть**

Run: `python -m pytest tests/test_config.py -q`
Expected: `ModuleNotFoundError: No module named 'config'`.

- [ ] **Step 4: Реализовать `config.py`**

`GENRE_STYLES` заполнить ровно так (палитры можно слегка корректировать только по контрасту, но не менять набор жанров):

```python
GENRE_STYLES = {
    "pop": GenreStyle(
        ("colorful concert confetti", "sunset bokeh", "bright stage lights"),
        ("#FF6B6B", "#FFD166", "#06D6A0"), "#FFD166"),
    "dance": GenreStyle(
        ("neon party lights", "club laser show", "festival crowd night"),
        ("#F72585", "#4CC9F0", "#7209B7"), "#F72585"),
    "rock": GenreStyle(
        ("dark concert stage smoke", "electric guitar closeup", "moody spotlight"),
        ("#E63946", "#2B2D42", "#F4A261"), "#E63946"),
    "metal": GenreStyle(
        ("industrial dark texture", "fire sparks black", "abandoned factory"),
        ("#C1121F", "#495057", "#0B090A"), "#C1121F"),
    "rap": GenreStyle(
        ("urban night neon city", "graffiti wall dark", "rain street lights"),
        ("#9D4EDD", "#AACC00", "#3A86FF"), "#AACC00"),
    "ballad": GenreStyle(
        ("soft pastel clouds", "calm lake dawn", "minimal soft light"),
        ("#CDB4DB", "#FFC8DD", "#BDE0FE"), "#FFAFCC"),
    "chill": GenreStyle(
        ("misty forest", "ocean horizon minimal", "cozy window rain"),
        ("#A3B18A", "#F1E9DB", "#8ECAE6"), "#8ECAE6"),
}
```

`load_env()` вызывает `load_dotenv(PROJECT_ROOT / ".env")`; `Settings` не читает env сам — ключ подставляет `main.py`.

- [ ] **Step 5: Написать падающие тесты утилит**

`tests/test_utils.py` — минимум эти случаи:

```python
import subprocess, sys, wave
from pathlib import Path
import pytest
from utils import (KaraokeError, SetupError, cache_key, ensure_ffmpeg, probe_duration,
                   resolve_device, run_command, song_slug)

def test_slug_transliterates_cyrillic():
    assert song_slug("Группа крови", "Кино") == "kino-gruppa-krovi"

def test_cache_key_is_stable_and_short():
    a = cache_key("Группа крови", "Кино")
    assert a == cache_key("Группа крови", "Кино")
    assert len(a) == 8
    assert a != cache_key("Группа крови", "Кино (remix)")

def test_run_command_raises_with_output():
    with pytest.raises(KaraokeError) as exc:
        run_command([sys.executable, "-c", "import sys; print('out'); sys.stderr.write('boom'); sys.exit(3)"],
                    stage="тест")
    assert "boom" in exc.value.output
    assert exc.value.stage == "тест"

def test_run_command_check_false_returns_code():
    cp = run_command([sys.executable, "-c", "raise SystemExit(4)"], stage="тест", check=False)
    assert cp.returncode == 4

def test_probe_duration_reads_wave(tmp_path):
    wav = tmp_path / "tone.wav"
    with wave.open(str(wav), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b"\x00\x00" * 8000)
    assert 0.9 < probe_duration(wav) < 1.1

def test_ensure_ffmpeg_uses_shim(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg-src.exe"; fake.write_bytes(b"x")
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr("imageio_ffmpeg.get_ffmpeg_exe", lambda: str(fake))
    result = ensure_ffmpeg(tmp_path)
    assert result == tmp_path / ".bin" / "ffmpeg.exe" and result.exists()

def test_resolve_device(monkeypatch):
    assert resolve_device("cpu") == "cpu"
    monkeypatch.setattr("utils.cuda_available", lambda: False)
    assert resolve_device("auto") == "cpu"
    with pytest.raises(SetupError):
        resolve_device("cuda")
```

- [ ] **Step 6: Реализовать `utils.py`**

Требования к реализации:

- `normalize_text`: `unicodedata.normalize("NFKC", value).casefold()`, схлопнуть пробелы, обрезать.
- `song_slug`: `slugify(f"{artist} {title}" if artist else title, lowercase=True, max_length=80)`; пустой результат → `"song"`.
- `sha256_file`: читать блоками по 1 МБ; `sha256_text` — UTF-8.
- `run_command`: `subprocess.run(..., capture_output=True, text=True, encoding="utf-8", errors="replace")`; в debug логировать команду; при `returncode != 0` и `check=True` — `KaraokeError(stage, f"команда завершилась с кодом {code}", hint)`, положить `stdout+stderr` в `exc.output`, в лог — последние 30 строк.
- `ensure_ffmpeg`: `shutil.which("ffmpeg")` → вернуть `Path`; иначе взять `imageio_ffmpeg.get_ffmpeg_exe()`, скопировать в `<project>/.bin/ffmpeg.exe`, добавить `.bin` в начало `os.environ["PATH"]`, вернуть путь. Не падать, если файл уже есть.
- `probe_duration`: `mutagen.File(str(path))`; если файл/длительность недоступны — `KaraokeError("аудио", ...)`.
- `cuda_available`: ленивый `import torch`, вернуть `torch.cuda.is_available()`; любые исключения → `False`.
- `resolve_device`: `cpu` → `cpu`; `auto` → `cuda` при доступной CUDA, иначе `cpu`; `cuda` без CUDA → `SetupError` с подсказкой про CPU-сборку; иное значение → `ValueError`.

- [ ] **Step 7: Прогнать тесты**

Run: `python -m pytest tests/test_config.py tests/test_utils.py -q`
Expected: все зелёные. Если `python-slugify` ещё не установлен — установить только `pytest python-slugify python-dotenv mutagen imageio-ffmpeg` (полный набор — в Task 2).

- [ ] **Step 8: Коммит**

```powershell
git add .gitignore requirements.txt .env.example pytest.ini config.py utils.py tests
git commit -m "feat: project skeleton, settings and shared utilities"
```

---

## Task 2. Окружение и контракт autolrc

**Files:**
- Create: `scripts/contract_check.py`
- Create: `tests/test_contract_check.py`

**Step 0: окружение**

```powershell
cd F:\Users\happy\Documents\karaoke-mvp
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu124
pip install -r requirements.txt
```

Если установка CUDA-сборки или `torch.cuda.is_available()` падает — поставить CPU-сборку:

```powershell
pip uninstall -y torch torchaudio
pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cpu
```

Проверка:

```powershell
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
python -c "import demucs, autolrc, moviepy, yt_dlp, stable_whisper; print('imports ok')"
python -m autolrc --help
python -m autolrc align --help
python -m autolrc doctor
```

Expected: импорты без ошибок; в `align --help` есть `--audio`, `--lyrics`, `--output`, `--lang`, `--model`, `--device`, `--enhanced-lrc`, `--json-report`; `doctor` не сообщает о missing dependencies. Если флаги отличаются — **остановиться** и обновить `lyrics_sync.py`-часть плана до кода.

- [ ] **Step 1: Написать падающий тест валидатора**

`tests/test_contract_check.py`:

```python
from pathlib import Path
from scripts.contract_check import validate_outputs

def _write_ok(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    (d / "lyrics.lrc").write_text("[00:01.00]Привет\n", encoding="utf-8")
    (d / "lyrics.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nПривет\n", encoding="utf-8")
    (d / "lyrics.vtt").write_text("WEBVTT\n", encoding="utf-8")
    (d / "lyrics.json").write_text('{"average_confidence": 0.9}', encoding="utf-8")

def test_validate_ok(tmp_path):
    _write_ok(tmp_path)
    assert validate_outputs(tmp_path) == []

def test_validate_reports_missing_and_empty(tmp_path):
    errors = validate_outputs(tmp_path)
    assert any("lyrics.lrc" in e for e in errors)
    _write_ok(tmp_path)
    (tmp_path / "lyrics.lrc").write_text("no timestamps", encoding="utf-8")
    assert any("таймин" in e for e in validate_outputs(tmp_path))
    (tmp_path / "lyrics.json").write_text("{}", encoding="utf-8")
    assert any("average_confidence" in e for e in validate_outputs(tmp_path))
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_contract_check.py -q`
Expected: `ModuleNotFoundError: No module named 'scripts'` (или ImportError).

- [ ] **Step 3: Реализовать `scripts/contract_check.py`**

```python
"""Ручная проверка контракта autolrc на коротком фрагменте.

Запуск:
  python -m scripts.contract_check --audio excerpt.wav --lyrics lyrics.txt --outdir tmp/contract
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

TIMESTAMP = re.compile(r"\[\d{1,3}:\d{2}(?:\.\d{1,3})?\]")

def validate_outputs(workdir: Path) -> list[str]:
    errors: list[str] = []
    for name in ("lyrics.lrc", "lyrics.json", "lyrics.srt", "lyrics.vtt"):
        if not (workdir / name).exists():
            errors.append(f"нет файла {name}")
    lrc = workdir / "lyrics.lrc"
    if lrc.exists() and not TIMESTAMP.search(lrc.read_text(encoding="utf-8")):
        errors.append("в lyrics.lrc нет таймингов")
    report = workdir / "lyrics.json"
    if report.exists():
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"lyrics.json не JSON: {exc}")
        else:
            if "average_confidence" not in data:
                errors.append("в lyrics.json нет average_confidence")
    return errors

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--audio", type=Path, required=True)
    p.add_argument("--lyrics", type=Path, required=True)
    p.add_argument("--outdir", type=Path, required=True)
    p.add_argument("--lang", default="ru")
    p.add_argument("--model", default="small")
    args = p.parse_args(argv)
    args.outdir.mkdir(parents=True, exist_ok=True)
    out = args.outdir / "lyrics.lrc"
    cmd = [sys.executable, "-m", "autolrc", "align",
           "--audio", str(args.audio), "--lyrics", str(args.lyrics),
           "--output", str(out), "--lang", args.lang, "--model", args.model,
           "--device", "auto", "--enhanced-lrc", "--json-report"]
    print(" ".join(cmd))
    cp = subprocess.run(cmd, text=True, encoding="utf-8", errors="replace")
    if cp.returncode != 0:
        print(f"autolrc завершился с кодом {cp.returncode}", file=sys.stderr)
        return 1
    errors = validate_outputs(args.outdir)
    for error in errors:
        print(f"ОШИБКА: {error}", file=sys.stderr)
    return 1 if errors else 0

if __name__ == "__main__":
    raise SystemExit(main())
```

`scripts/__init__.py` не нужен: запуск идёт как `python -m scripts.contract_check` из корня; для импорта в тесте достаточно namespace-package на Python 3.12. Если импорт не работает — добавить пустой `scripts/__init__.py`.

- [ ] **Step 4: Прогнать тест**

Run: `python -m pytest tests/test_contract_check.py -q`
Expected: 2 passed.

- [ ] **Step 5: Коммит**

```powershell
git add scripts tests/test_contract_check.py
git commit -m "test: autolrc runtime contract checker"
```

> Полный прогон на 10-секундном фрагменте реального вокала выполняется в Task 12, перед приёмкой рендера. Проверка CLI и схемы отчёта уже сделана по исходникам wheel в дизайне; этот скрипт — страховка от расхождений версии.

---

## Task 3. Парсер LRC

**Files:**
- Create: `lyrics_sync.py` (пока только модели и парсер)
- Create: `tests/test_lrc.py`

**Interfaces:**

```python
@dataclass(frozen=True)
class WordTiming:
    start: float
    text: str

@dataclass
class LyricsLine:
    start: float
    end: float
    text: str
    words: list[WordTiming] = field(default_factory=list)

def parse_lrc(text: str, audio_duration: float) -> list[LyricsLine]
def read_lrc(path: Path, audio_duration: float) -> list[LyricsLine]
def strip_lrc_tags(text: str) -> str       # оставить только текст, убрать [..] и <..>
```

**Правила парсера:**

- Строка формата `[mm:ss.xx]` или `[mm:ss.xxx]`, минут до 3 цифр, секунд 0–59.
- Несколько таймстампов в начале — продублировать текст для каждого (`[00:01.00][00:05.00]Припев`).
- Метаданные `[ti:...]`, `[ar:...]`, `[al:...]`, `[offset:...]` игнорировать.
- Пустой текст после таймстампов — пропускать.
- Enhanced LRC: `<mm:ss.xx>` перед словом; текст до первого тега (если есть) — слово со стартом строки.
- Строки сортируются по `start`; `end` = старт следующей строки, у последней — `audio_duration` (если `audio_duration <= start`, добавить 5 с).
- Битые таймстампы (`[aa:bb]`, секунды ≥ 60) — пропускать строку.

- [ ] **Step 1: Написать падающие тесты**

`tests/test_lrc.py`:

```python
import pytest
from lyrics_sync import parse_lrc, strip_lrc_tags

def test_plain_lrc():
    lines = parse_lrc("[00:01.00]One\n[00:03.50]Two\n", 5.0)
    assert [(l.start, l.end, l.text) for l in lines] == [(1.0, 3.5, "One"), (3.5, 5.0, "Two")]
    assert lines[0].words == []

def test_enhanced_lrc_words():
    lines = parse_lrc("[00:10.00]<00:10.00>Hello <00:10.80>world\n[00:12.00]Next\n", 14.0)
    assert lines[0].end == 12.0
    assert [(w.start, w.text) for w in lines[0].words] == [(10.0, "Hello "), (10.8, "world")]
    assert lines[0].text == "Hello world"

def test_multiple_timestamps_duplicate_line():
    lines = parse_lrc("[00:01.00][00:05.00]Again\n", 6.0)
    assert [(l.start, l.end, l.text) for l in lines] == [(1.0, 5.0, "Again"), (5.0, 6.0, "Again")]

def test_metadata_empty_and_malformed_are_skipped():
    text = "[ti:Song]\n[ar:Artist]\n[00:01.00]\n[aa:bb]bad\n[00:61.00]bad seconds\n[00:02.00]ok\n"
    lines = parse_lrc(text, 4.0)
    assert [(l.start, l.text) for l in lines] == [(2.0, "ok")]

def test_lines_are_sorted():
    lines = parse_lrc("[00:05.00]b\n[00:01.00]a\n", 7.0)
    assert [l.text for l in lines] == ["a", "b"]

def test_prefix_text_becomes_first_word():
    lines = parse_lrc("[00:01.00]Intro <00:02.00>word\n", 4.0)
    assert [(w.start, w.text) for w in lines[0].words] == [(1.0, "Intro "), (2.0, "word")]

def test_last_line_end_falls_back_to_five_seconds():
    lines = parse_lrc("[00:10.00]late\n", 8.0)
    assert lines[0].end == 15.0

def test_strip_tags():
    assert strip_lrc_tags("[00:01.00]<00:01.00>Hello <00:02.00>world") == "Hello world"
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_lrc.py -q`
Expected: `ImportError: cannot import name 'parse_lrc'`.

- [ ] **Step 3: Реализовать парсер**

Регулярки:

```python
TIMESTAMP_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")
WORD_RE = re.compile(r"<(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?>")
LINE_RE = re.compile(r"^((?:\[\d{1,3}:\d{2}(?:\.\d{1,3})?\])+)(.*)$")
```

`_ts_to_seconds(minutes, seconds, frac)` — `frac` дополнить/обрезать до 3 знаков (`"5"` → 0.5, `"50"` → 0.50, `"500"` → 0.500).

Алгоритм:

1. Для каждой строки — `LINE_RE.match(line.strip())`; иначе пропустить.
2. Все таймстампы из группы 1; если парсинг любого даёт секунды ≥ 60 — пропустить строку.
3. Хвост разобрать на слова: `WORD_RE.split`/`finditer`; текст между тегами — `WordTiming`.
4. Если слов нет — `text` = хвост.strip(), `words=[]`.
5. Добавить `(start, text, words)` для каждого таймстампа.
6. Отсортировать; проставить `end`.
7. `read_lrc` читает UTF-8 с `errors="replace"`.

- [ ] **Step 4: Прогнать тесты**

Run: `python -m pytest tests/test_lrc.py -q`
Expected: 8 passed.

- [ ] **Step 5: Коммит**

```powershell
git add lyrics_sync.py tests/test_lrc.py
git commit -m "feat: LRC and enhanced-LRC parser"
```

## Task 4. Язык и LRCLIB

**Files:**
- Modify: `lyrics_sync.py`
- Create: `tests/test_language.py`, `tests/test_lrclib.py`

**Interfaces:**

```python
LRCLIB_API_URL = "https://lrclib.net/api/search"

@dataclass(frozen=True)
class LrclibRecord:
    id: int
    track_name: str
    artist_name: str
    duration: float | None
    plain_lyrics: str
    synced_lyrics: str
    instrumental: bool

def detect_language(text: str) -> str
def parse_lrclib_record(raw: dict) -> LrclibRecord
def pick_lrclib_record(records: Sequence[LrclibRecord], duration: float | None,
                       title: str, artist: str | None) -> LrclibRecord | None
def record_reference_text(record: LrclibRecord) -> str
def fetch_lrclib(title: str, artist: str | None, duration: float | None,
                 session: requests.Session | None = None) -> LrclibRecord
```

- [ ] **Step 1: Написать падающие тесты языка**

`tests/test_language.py`:

```python
import pytest
from lyrics_sync import detect_language

@pytest.mark.parametrize("text,expected", [
    ("Привет, как дела?", "ru"),
    ("Hello, how are you?", "en"),
    ("Hello Привет мир", "ru"),      # кириллицы больше
    ("Привет Hello world today", "en"),
    ("안녕하세요", "ko"),
    ("こんにちは世界", "ja"),
    ("你好世界", "zh"),
    ("12345 !!!", "en"),
    ("", "en"),
])
def test_detect_language(text, expected):
    assert detect_language(text) == expected
```

- [ ] **Step 2: Реализовать `detect_language` и прогнать**

Порядок проверок: хангыль → `ko`; кана → `ja`; хань → `zh`; иначе сравнить количество кириллических и латинских букв; при `cyrillic > 0 and cyrillic >= latin` → `ru`; при `latin > 0` → `en`; иначе `en`.

Run: `python -m pytest tests/test_language.py -q`
Expected: 9 passed.

- [ ] **Step 3: Написать падающие тесты LRCLIB**

`tests/test_lrclib.py`:

```python
import pytest
from lyrics_sync import (LrclibRecord, LyricsNotFoundError, fetch_lrclib,
                         pick_lrclib_record, record_reference_text)

def rec(id=1, duration=200.0, title="Группа крови", artist="Кино",
        plain="Текст", synced="", instrumental=False):
    return LrclibRecord(id, title, artist, duration, plain, synced, instrumental)

def test_instrumental_and_empty_are_ignored():
    assert pick_lrclib_record([rec(1, instrumental=True)], 200, "Группа крови", "Кино") is None
    assert pick_lrclib_record([], 200, "x", None) is None

def test_close_duration_wins_over_similarity():
    close = rec(1, duration=205, title="Совсем другое", artist="X")
    far = rec(2, duration=260, title="Группа крови", artist="Кино")
    assert pick_lrclib_record([far, close], 200, "Группа крови", "Кино").id == 1

def test_duration_boundary_ten_seconds_is_accepted():
    assert pick_lrclib_record([rec(duration=210)], 200, "Группа крови", "Кино").id == 1

def test_no_duration_uses_similarity():
    a = rec(1, title="Другое", artist="X", duration=None)
    b = rec(2, title="Группа крови", artist="Кино", duration=None)
    assert pick_lrclib_record([a, b], None, "Группа крови", "Кино").id == 2

def test_reference_prefers_plain_then_synced():
    assert record_reference_text(rec(plain="Строка")) == "Строка"
    synced = "[00:01.00]Строка\n[00:02.00]Вторая"
    assert record_reference_text(rec(plain="", synced=synced)) == "Строка\nВторая"
    with pytest.raises(LyricsNotFoundError):
        record_reference_text(rec(plain="", synced=""))

class FakeResponse:
    status_code = 200
    def __init__(self, data): self._data = data
    def json(self): return self._data

class FakeSession:
    def __init__(self, data): self.data = data; self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.data)

def test_fetch_uses_track_and_artist_params():
    session = FakeSession([{"id": 7, "trackName": "Группа крови", "artistName": "Кино",
                             "duration": 200, "plainLyrics": "Текст", "syncedLyrics": "",
                             "instrumental": False}])
    result = fetch_lrclib("Группа крови", "Кино", 200, session=session)
    assert result.id == 7
    url, kwargs = session.calls[0]
    assert url == "https://lrclib.net/api/search"
    assert kwargs["params"] == {"track_name": "Группа крови", "artist_name": "Кино"}
    assert kwargs["headers"]["User-Agent"].startswith("KaraokeMVP/")

def test_fetch_without_artist_uses_q():
    session = FakeSession([])
    with pytest.raises(LyricsNotFoundError):
        fetch_lrclib("Название", None, 100, session=session)
    assert session.calls[0][1]["params"] == {"q": "Название"}
```

- [ ] **Step 4: Реализовать LRCLIB**

- `pick_lrclib_record`: отфильтровать `instrumental`; ключ сортировки — `(0 if duration is None or rec.duration is None or abs(rec.duration - duration) <= 10 else 1, abs(rec.duration - duration) if ... else 0, -similarity)`, где `similarity = fuzz.token_set_ratio(title, rec.track_name) + (fuzz.token_set_ratio(artist, rec.artist_name) if artist else 0)`.
- `record_reference_text`: `plain_lyrics.strip()`; иначе `strip_lrc_tags(synced_lyrics)`; пусто → `LyricsNotFoundError("текст", "в записи LRCLIB нет текста", hint="передайте --lyrics путь/к/тексту.txt")`.
- `fetch_lrclib`: `session or requests.Session()`; GET с `params` (`track_name`+`artist_name` или `q`), `headers={"User-Agent": LRCLIB_USER_AGENT}`, `timeout=20`; не-200 → `LyricsNotFoundError` с подсказкой; пустой список/нет подходящей записи → `LyricsNotFoundError("текст", f"LRCLIB не нашёл «{title}»", hint="...")`.
- `parse_lrclib_record`: поля API `trackName`, `artistName`, `plainLyrics`, `syncedLyrics`, `duration`, `instrumental`; отсутствующие строки → `""`.

- [ ] **Step 5: Прогнать тесты и закоммитить**

Run: `python -m pytest tests/test_language.py tests/test_lrclib.py -q`
Expected: все зелёные.

```powershell
git add lyrics_sync.py tests/test_language.py tests/test_lrclib.py
git commit -m "feat: script-based language detection and LRCLIB client"
```

---

## Task 5. Скачивание и локальное аудио

**Files:**
- Create: `downloader.py`
- Create: `tests/test_downloader.py`

**Interfaces:**

```python
@dataclass
class Track:
    title: str
    artist: str | None
    duration: float | None
    source_path: Path
    video_id: str | None = None
    webpage_url: str | None = None

def split_song_query(song: str, artist: str | None) -> tuple[str | None, str]
def clean_title(raw: str) -> str
def score_candidate(entry: dict, title: str, artist: str | None, median_duration: float | None) -> float | None
def pick_best_candidate(entries: list[dict], title: str, artist: str | None) -> dict
def local_track(path: Path, song: str, artist: str | None, song_dir: Path) -> Track
def download_track(settings: Settings, song_dir: Path, logger: logging.Logger) -> Track
```

**Правила выбора кандидата:**

- Отбросить (`None`): длительность `< 60` или `> 900`; `live_status` в `{"is_live", "is_upcoming"}`; `_type` не `url`/`video` (плейлисты).
- `median_duration` — медиана длительностей оставшихся кандидатов; штраф `min(abs(duration - median_duration) / 10, 20)` (если длительность есть).
- Штраф `-40` за каждое слово из `cover`, `karaoke`, `instrumental`, `reaction`, `tutorial`, `slowed`, `remix`, `8d` в заголовке (регистронезависимо).
- Бонусы: uploader/channel оканчивается на `- Topic` → `+25`; `official audio` в заголовке → `+10`; `official video` → `+5`.
- База: `fuzz.token_set_ratio(clean_title(entry_title), title)`; если artist задан — `+ 0.5 * fuzz.token_set_ratio(artist, uploader или channel)`.
- `pick_best_candidate` возвращает запись с максимальным счётом; при пустом списке — `DownloadError("скачивание", "не найдено подходящих результатов", hint=...)`.

- [ ] **Step 1: Написать падающие тесты**

`tests/test_downloader.py`:

```python
import wave
import pytest
from downloader import (DownloadError, clean_title, local_track,
                        pick_best_candidate, split_song_query)

def test_split_song_query():
    assert split_song_query("Кино - Группа крови", None) == ("Кино", "Группа крови")
    assert split_song_query("Кино – Группа крови", None) == ("Кино", "Группа крови")
    assert split_song_query("Кино — Группа крови", None) == ("Кино", "Группа крови")
    assert split_song_query("Jay-Z - 99 Problems", None) == ("Jay-Z", "99 Problems")
    assert split_song_query("Просто песня", None) == (None, "Просто песня")
    assert split_song_query("Группа крови", "Кино") == ("Кино", "Группа крови")

def test_clean_title():
    assert clean_title("Группа крови (Official Video) [HD]") == "Группа крови"
    assert clean_title("Группа крови (Lyrics)") == "Группа крови"
    assert clean_title("Кино - Группа крови | Official Audio") == "Кино - Группа крови"

def entry(title, duration=200, uploader="Someone", live_status="not_live"):
    return {"title": title, "duration": duration, "uploader": uploader,
            "channel": uploader, "live_status": live_status, "webpage_url": "https://y/1",
            "id": "1", "_type": "url"}

def test_filters_short_long_and_live():
    entries = [entry("short", 30), entry("long", 1200), entry("live", 200, live_status="is_live")]
    with pytest.raises(DownloadError):
        pick_best_candidate(entries, "Кино Группа крови", "Кино")

def test_prefers_topic_and_penalizes_cover():
    entries = [entry("Группа крови (cover)", 200, "CoverGuy"),
               entry("Группа крови", 200, "Кино - Topic")]
    assert pick_best_candidate(entries, "Группа крови", "Кино")["uploader"] == "Кино - Topic"

def test_local_track_reads_tags_fallback_and_duration(tmp_path):
    src = tmp_path / "Кино - Группа крови.wav"
    with wave.open(str(src), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(8000); f.writeframes(b"\x00\x00" * 8000)
    song_dir = tmp_path / "cache"; song_dir.mkdir()
    track = local_track(src, "Кино - Группа крови", None, song_dir)
    assert track.artist == "Кино" and track.title == "Группа крови"
    assert track.source_path.exists() and 0.9 < track.duration < 1.1
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_downloader.py -q`
Expected: `ModuleNotFoundError: No module named 'downloader'`.

- [ ] **Step 3: Реализовать `downloader.py`**

- `split_song_query`: явный `artist` → `(artist, song.strip())`; иначе искать первый из разделителей `" - "`, `" – "`, `" — "`; делить по первому вхождению; не найден → `(None, song.strip())`.
- `clean_title`: вырезать регистронезависимые `(...)`/`[...]`, содержащие `official video`, `official audio`, `official music video`, `lyrics`, `lyric video`, `visualizer`, `hd`, `4k`, `remaster`; вырезать хвост после `|`; схлопнуть пробелы; убрать висящие `-`.
- `local_track`: скопировать в `song_dir / f"source{path.suffix.lower()}"`; теги `mutagen.File(..., easy=True)` (`title`, `artist`); если тегов нет — `split_song_query(path.stem, None)`; длительность `probe_duration`; вернуть `Track`.
- `download_track`:
  - `settings.audio_path` → `local_track`.
  - Иначе `artist, title = split_song_query(settings.song, settings.artist)`, `query = " ".join(filter(None, [artist, title]))`.
  - Поиск: `YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "noplaylist": True, "skip_download": True})`, `extract_info(f"ytsearch10:{query}", download=False)`, `entries`.
  - Скачивание: опции `format="bestaudio/best"`, `noplaylist=True`, `retries=3`, `socket_timeout=30`, `outtmpl=str(song_dir / "download.%(ext)s")`, `postprocessors=[{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]`, `cookiesfrombrowser=(settings.cookies_from_browser,)` при наличии.
  - `download([entry["webpage_url"]])`; найти `download.mp3` (или `glob("download*.mp3")`), переименовать в `source.mp3`.
  - `Track.title` — из split-запроса; если artist не был задан и в split его нет — взять `entry.get("artist")` / `creator` / uploader без `" - Topic"`. Длительность — `entry.get("duration") or probe_duration(...)`.
  - Исключения `yt_dlp.utils.DownloadError` → `DownloadError("скачивание", str(exc), hint="обновите yt-dlp, укажите --audio или --cookies-from-browser")`.
- Сохранять `download_info.json` будет `main.py` из полей `Track` и выбранной записи (см. Task 11).

- [ ] **Step 4: Прогнать тесты**

Run: `python -m pytest tests/test_downloader.py -q`
Expected: 6 passed.

- [ ] **Step 5: Коммит**

```powershell
git add downloader.py tests/test_downloader.py
git commit -m "feat: YouTube search/download and local audio track"
```

---

## Task 6. Разделение Demucs

**Files:**
- Create: `separator.py`
- Create: `tests/test_separator.py`

**Interfaces:**

```python
def choose_demucs_model(requested: str | None, device: str) -> str
def build_demucs_command(source: Path, out_dir: Path, model: str, device: str,
                         segment: int | None = None) -> list[str]
def is_cuda_oom(text: str) -> bool
def validate_stems(vocals: Path, instrumental: Path) -> None
def separate(source: Path, song_dir: Path, *, device: str, model: str | None,
             project_root: Path, logger: logging.Logger,
             runner=run_command) -> tuple[Path, Path]
```

- [ ] **Step 1: Написать падающие тесты**

`tests/test_separator.py`:

```python
from pathlib import Path
from types import SimpleNamespace
import pytest
from separator import (SeparationError, build_demucs_command, choose_demucs_model,
                       is_cuda_oom, separate, validate_stems)

def test_model_choice():
    assert choose_demucs_model(None, "cuda") == "htdemucs_ft"
    assert choose_demucs_model(None, "cpu") == "htdemucs"
    assert choose_demucs_model("htdemucs", "cuda") == "htdemucs"

def test_command():
    cmd = build_demucs_command(Path("source.mp3"), Path("demucs"), "htdemucs", "cpu")
    assert cmd[:2] == [cmd[0], "-m"] and cmd[2] == "demucs"
    assert "--two-stems=vocals" in cmd and "-n" in cmd and "htdemucs" in cmd
    assert cmd[-1] == "source.mp3"
    with_segment = build_demucs_command(Path("s.mp3"), Path("o"), "m", "cuda", 7)
    assert with_segment[with_segment.index("--segment") + 1] == "7"
    assert with_segment[-1] == "s.mp3"

def test_cuda_oom_detection():
    assert is_cuda_oom("RuntimeError: CUDA out of memory. Tried to allocate")
    assert is_cuda_oom("torch.cuda.OutOfMemoryError")
    assert not is_cuda_oom("some other error")

def test_validate_missing(tmp_path):
    with pytest.raises(SeparationError):
        validate_stems(tmp_path / "vocals.wav", tmp_path / "instrumental.wav")

def test_fallback_to_cpu(tmp_path, monkeypatch):
    source = tmp_path / "source.mp3"; source.write_bytes(b"x")
    song_dir = tmp_path / "song"; song_dir.mkdir()
    calls = []

    def fake_runner(cmd, **kwargs):
        calls.append((cmd, kwargs))
        device = cmd[cmd.index("-d") + 1]
        if device == "cuda":
            return SimpleNamespace(returncode=1, stdout="", stderr="CUDA out of memory")
        model = cmd[cmd.index("-n") + 1]
        out = Path(cmd[cmd.index("--out") + 1]) / model / "source"
        out.mkdir(parents=True)
        (out / "vocals.wav").write_bytes(b"RIFF")
        (out / "no_vocals.wav").write_bytes(b"RIFF")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("separator.validate_stems", lambda v, i: None)
    vocals, instrumental = separate(source, song_dir, device="cuda", model=None,
                                    project_root=tmp_path, logger=None, runner=fake_runner)
    assert vocals == song_dir / "vocals.wav" and instrumental.exists()
    assert [c[0][c[0].index("-d") + 1] for c in calls] == ["cuda", "cuda", "cpu"]
    assert calls[1][1]["env"]["PYTORCH_NO_CUDA_MEMORY_CACHING"] == "1"
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_separator.py -q`
Expected: `ModuleNotFoundError: No module named 'separator'`.

- [ ] **Step 3: Реализовать `separator.py`**

- `choose_demucs_model`: заданная модель как есть; иначе `htdemucs_ft` для `cuda`, `htdemucs` для `cpu`.
- `build_demucs_command`: `[sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", model, "-d", device, "--out", str(out_dir)]` + `["--segment", str(segment)]` при наличии + `[str(source)]`.
- `is_cuda_oom`: `"out of memory" in text.lower()` или `"OutOfMemoryError" in text`.
- `validate_stems`: оба файла существуют, размер > 0, `probe_duration` > 0; иначе `SeparationError` с подсказкой.
- `separate`:
  1. `model_name = choose_demucs_model(model, device)`, `out_dir = song_dir / "demucs"`.
  2. Попытки: `(device, None, {})`; если `device == "cuda"` — `(device, 7, {"PYTORCH_NO_CUDA_MEMORY_CACHING": "1"})`; затем `("cpu", None, {})`.
  3. Каждую попытку вызывать `runner(cmd, stage="разделение", cwd=project_root, env={**os.environ, **extra}, check=False)`. `runner` может бросить `KaraokeError` (тогда смотреть `exc.output`); иначе смотреть `cp.returncode`, `cp.stderr`.
  4. При не-OOM ошибке — `SeparationError` с последними 30 строками; при OOM и следующей попытке — `logger.warning(...)`; если попытки кончились — `SeparationError` с подсказкой про CPU.
  5. После успеха: `out_dir / model_name / source.stem / "vocals.wav"` и `no_vocals.wav`; скопировать в `song_dir/vocals.wav` и `song_dir/instrumental.wav`; `validate_stems`; вернуть пути.
  6. В лог — предупреждение о первом скачивании весов Demucs.

- [ ] **Step 4: Прогнать тесты**

Run: `python -m pytest tests/test_separator.py -q`
Expected: 6 passed. Если fake-runner не создаёт `source.stem` — проверить, что `separate` использует `source.stem`.

- [ ] **Step 5: Коммит**

```powershell
git add separator.py tests/test_separator.py
git commit -m "feat: Demucs two-stem separation with CUDA fallback"
```

---

## Task 7. Выравнивание autolrc

**Files:**
- Modify: `lyrics_sync.py`
- Create: `tests/test_alignment.py`

**Interfaces:**

```python
@dataclass(frozen=True)
class AlignmentReport:
    average_confidence: float | None
    resolved_lines: int
    unresolved_lines: int

def build_autolrc_command(audio: Path, lyrics_txt: Path, output_lrc: Path, *,
                          title: str, artist: str | None, lang: str,
                          model: str, device: str) -> list[str]
def read_alignment_report(path: Path) -> AlignmentReport | None
def align_lyrics(audio: Path, lyrics_txt: Path, out_dir: Path, *,
                 title: str, artist: str | None, lang: str, model: str,
                 device: str, project_root: Path, logger: logging.Logger,
                 runner=run_command) -> tuple[Path, AlignmentReport | None]
def align_with_fallback(audio: Path, lyrics_txt: Path, out_dir: Path, *,
                        title: str, artist: str | None, lang: str, model: str,
                        device: str, project_root: Path,
                        synced_lrc: Path | None, logger: logging.Logger,
                        runner=run_command) -> Path
```

- [ ] **Step 1: Написать падающие тесты**

`tests/test_alignment.py`:

```python
import json
from pathlib import Path
import pytest
from lyrics_sync import (AlignmentError, KaraokeError, align_lyrics, align_with_fallback,
                         build_autolrc_command, read_alignment_report)

def test_command_includes_required_flags(tmp_path):
    cmd = build_autolrc_command(Path("vocals.wav"), Path("lyrics.txt"), Path("lyrics.lrc"),
                                title="Группа крови", artist="Кино", lang="ru",
                                model="small", device="cuda")
    for flag in ("--audio", "--lyrics", "--output", "--title", "--artist", "--lang",
                 "--model", "--device", "--enhanced-lrc", "--json-report"):
        assert flag in cmd
    assert cmd[:3] == [cmd[0], "-m", "autolrc"] and cmd[3] == "align"

def test_command_omits_artist_when_none(tmp_path):
    cmd = build_autolrc_command(Path("v.wav"), Path("l.txt"), Path("l.lrc"),
                                title="x", artist=None, lang="en", model="small", device="cpu")
    assert "--artist" not in cmd

def test_read_report(tmp_path):
    p = tmp_path / "lyrics.json"
    p.write_text(json.dumps({"average_confidence": 0.62, "resolved_line_count": 10,
                             "unresolved_line_count": 2}), encoding="utf-8")
    report = read_alignment_report(p)
    assert (report.average_confidence, report.resolved_lines, report.unresolved_lines) == (0.62, 10, 2)

def test_read_report_missing_or_broken(tmp_path):
    assert read_alignment_report(tmp_path / "nope.json") is None
    p = tmp_path / "bad.json"; p.write_text("{", encoding="utf-8")
    assert read_alignment_report(p) is None

def test_cuda_oom_retries_on_cpu(tmp_path):
    out = tmp_path / "lyrics.lrc"
    calls = []

    def fake_runner(cmd, **kwargs):
        calls.append(cmd)
        if "cuda" in cmd:
            exc = KaraokeError("выравнивание", "autolrc failed")
            exc.output = "CUDA out of memory"
            raise exc
        out.write_text("[00:01.00]Привет\n", encoding="utf-8")
        out.with_suffix(".json").write_text('{"average_confidence": 0.8}', encoding="utf-8")
        class CP: returncode = 0; stdout = ""; stderr = ""
        return CP()

    lrc, report = align_lyrics(Path("vocals.wav"), Path("lyrics.txt"), tmp_path,
                               title="x", artist=None, lang="ru", model="small",
                               device="cuda", project_root=tmp_path, logger=None,
                               runner=fake_runner)
    assert lrc.exists() and len(calls) == 2
    assert calls[0][calls[0].index("-d") + 1] == "cuda"
    assert calls[1][calls[1].index("-d") + 1] == "cpu"

def test_fallback_copies_synced_lrc(tmp_path):
    synced = tmp_path / "lyrics.synced.lrc"
    synced.write_text("[00:01.00]Привет\n", encoding="utf-8")
    def fail_runner(cmd, **kwargs):
        raise KaraokeError("выравнивание", "boom")
    lrc = align_with_fallback(Path("v.wav"), Path("l.txt"), tmp_path / "out",
                              title="x", artist=None, lang="ru", model="small",
                              device="cpu", project_root=tmp_path, synced_lrc=synced,
                              logger=None, runner=fail_runner)
    assert lrc.exists() and lrc.read_text(encoding="utf-8").startswith("[00:01.00]")

def test_no_fallback_raises_alignment_error(tmp_path):
    def fail_runner(cmd, **kwargs):
        raise KaraokeError("выравнивание", "boom")
    with pytest.raises(AlignmentError):
        align_with_fallback(Path("v.wav"), Path("l.txt"), tmp_path / "out",
                            title="x", artist=None, lang="ru", model="small",
                            device="cpu", project_root=tmp_path, synced_lrc=None,
                            logger=None, runner=fail_runner)
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_alignment.py -q`
Expected: ImportError на новых именах.

- [ ] **Step 3: Реализовать**

- Команда ровно: `[sys.executable, "-m", "autolrc", "align", "--audio", str(audio), "--lyrics", str(lyrics_txt), "--output", str(output_lrc), "--title", title]` + `["--artist", artist]` при наличии + `["--lang", lang, "--model", model, "--device", device, "--enhanced-lrc", "--json-report"]`.
- `read_alignment_report`: нет файла/битый JSON → `None`; вернуть `AlignmentReport` с `data.get(...)`.
- `align_lyrics`: запуск с `cwd=project_root`; если `KaraokeError` и `is_cuda_oom(exc.output)` и `device != "cpu"` — warning и повтор с `device="cpu"`; иначе обернуть в `AlignmentError` с подсказкой (`--whisper-model medium`, `--lyrics`, `--device cpu`). После успеха проверить `read_lrc(output_lrc, audio_duration≈...)`: файл есть и есть хотя бы одна строка; иначе `AlignmentError`. Если `report.average_confidence is not None and < 0.5` — warning, но успех. Вернуть `(output_lrc, report)`.
- `align_with_fallback`: `try align_lyrics(...)`, кроме `KaraokeError`: если `synced_lrc` существует и парсится — скопировать в `out_dir/lyrics.lrc` (создать каталог), warning «использую готовый synced LRC, тайминги могут не совпадать»; иначе `AlignmentError`. Возвращать путь LRC.
- Для проверки LRC в `align_lyrics` длительность аудио не обязательна: `parse_lrc(text, duration=None)` не поддерживает `None`, поэтому использовать `probe_duration(audio)`; если не удалось — передать `10**9`.

- [ ] **Step 4: Прогнать тесты**

Run: `python -m pytest tests/test_alignment.py -q`
Expected: 7 passed.

- [ ] **Step 5: Коммит**

```powershell
git add lyrics_sync.py tests/test_alignment.py
git commit -m "feat: autolrc alignment with CPU retry and synced-LRC fallback"
```

## Task 8. Жанровые фоны

**Files:**
- Create: `backgrounds.py`
- Create: `tests/test_backgrounds.py`

**Interfaces:**

```python
@dataclass
class BackgroundSet:
    paths: list[Path]
    credits: list[str | None]
    credit_urls: list[str | None] = field(default_factory=list)

UNSPLASH_RANDOM_URL = "https://api.unsplash.com/photos/random"

def fit_image(img: Image.Image, size: tuple[int, int]) -> Image.Image
def generate_local_background(genre: str, size: tuple[int, int], seed: int, variant: int) -> Image.Image
def generate_local_backgrounds(genre: str, size: tuple[int, int], seed: int) -> list[Image.Image]
def save_background_set(directory: Path, images: list[Image.Image],
                        credits: list[str | None], credit_urls: list[str | None]) -> BackgroundSet
def load_background_set(directory: Path) -> BackgroundSet | None
def fetch_unsplash(key: str, style: GenreStyle, size: tuple[int, int],
                   session: requests.Session | None = None
                   ) -> tuple[list[Image.Image], list[str], list[str]]
def ensure_backgrounds(settings: Settings, logger: logging.Logger,
                       session: requests.Session | None = None) -> BackgroundSet
```

- [ ] **Step 1: Написать падающие тесты**

`tests/test_backgrounds.py`:

```python
from io import BytesIO
from pathlib import Path
import pytest
from PIL import Image
from config import GENRE_STYLES, Settings
from backgrounds import (ensure_backgrounds, fit_image, generate_local_background,
                         generate_local_backgrounds, load_background_set, save_background_set)

def test_fit_image_covers_exact_size():
    img = Image.new("RGB", (800, 1200), "red")
    out = fit_image(img, (640, 360))
    assert out.size == (640, 360) and out.mode == "RGB"

def test_local_backgrounds_are_deterministic():
    a = generate_local_backgrounds("rock", (320, 180), seed=1)
    b = generate_local_backgrounds("rock", (320, 180), seed=1)
    assert len(a) == 3 and all(i.size == (320, 180) and i.mode == "RGB" for i in a)
    assert [i.tobytes() for i in a] == [i.tobytes() for i in b]
    assert generate_local_background("rock", (320, 180), 1, 0).tobytes() != \
           generate_local_background("rock", (320, 180), 1, 1).tobytes()

def test_save_and_load_roundtrip(tmp_path):
    images = generate_local_backgrounds("pop", (160, 90), 2)
    saved = save_background_set(tmp_path, images, ["A", None, "C"], ["", "", ""])
    assert [p.exists() for p in saved.paths] == [True, True, True]
    loaded = load_background_set(tmp_path)
    assert loaded is not None and loaded.credits == ["A", None, "C"]
    (tmp_path / "bg2.jpg").unlink()
    assert load_background_set(tmp_path) is None

def test_ensure_without_key_uses_local(tmp_path):
    settings = Settings(song="x", genre="rock", cache_dir=tmp_path / "cache")
    result = ensure_backgrounds(settings, logger=None)
    assert len(result.paths) == 3 and all(p.exists() for p in result.paths)
    assert result.credits == [None, None, None]

class FakeResponse:
    def __init__(self, data=None, content=b"", status=200):
        self._data, self.content, self.status_code = data, content, status
    def json(self): return self._data

class FakeSession:
    def __init__(self, photos, status=200):
        self.photos, self.status = photos, status
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if "api.unsplash.com" in url:
            return FakeResponse(self.photos, status=self.status)
        return FakeResponse(content=b"jpegbytes")

def _photo(name):
    buf = BytesIO(); Image.new("RGB", (800, 600), "blue").save(buf, format="JPEG")
    return {"urls": {"regular": f"https://img/{name}.jpg"},
            "user": {"name": f"Photographer {name}"}, "links": {"html": f"https://u/{name}"}}

def test_ensure_with_unsplash_key_saves_credits(tmp_path, monkeypatch):
    settings = Settings(song="x", genre="pop", cache_dir=tmp_path / "cache", unsplash_key="KEY")
    session = FakeSession([_photo("a"), _photo("b"), _photo("c")])
    monkeypatch.setattr("backgrounds.Image.open",
                        lambda fp: Image.new("RGB", (800, 600), "blue"))
    result = ensure_backgrounds(settings, logger=None, session=session)
    assert len(result.paths) == 3
    assert result.credits == ["Photographer a", "Photographer b", "Photographer c"]
    assert result.credit_urls[0] == "https://u/a"
    auth = session.calls[0][1]["headers"]["Authorization"]
    assert auth == "Client-ID KEY"

def test_unsplash_failure_falls_back_to_local(tmp_path):
    settings = Settings(song="x", genre="pop", cache_dir=tmp_path / "cache", unsplash_key="KEY")
    session = FakeSession([], status=500)
    result = ensure_backgrounds(settings, logger=None, session=session)
    assert len(result.paths) == 3 and result.credits == [None, None, None]
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_backgrounds.py -q`
Expected: `ModuleNotFoundError: No module named 'backgrounds'`.

- [ ] **Step 3: Реализовать**

- `fit_image`: cover-crop по центру; результат ровно `size`, `RGB`.
- `generate_local_background`: numpy-массив `(h, w, 3) float32`; вертикальный градиент `palette[0] → palette[1]`; 2–3 радиальных пятна цвета `palette[2]` (случайные центр/радиус от `np.random.default_rng(seed * 1000 + variant)`); гауссов шум σ≈5; виньетка (затемнение к краям). Клипнуть 0–255, `Image.fromarray(..., "RGB")`.
- `generate_local_backgrounds`: варианты 0,1,2; `seed = int(sha256_text(genre)[:8], 16)` внутри функции, если нужен; сигнатура уже принимает seed.
- `save_background_set`: `directory.mkdir(parents=True, exist_ok=True)`; сохранять `bg1.jpg`, `bg2.jpg`, `bg3.jpg` (quality=90); `credits.json` — список `{"credit": ..., "url": ...}`; вернуть `BackgroundSet`.
- `load_background_set`: все 3 файла + `credits.json` существуют и читаются → `BackgroundSet`; иначе `None`.
- `fetch_unsplash`: для каждого из 3 `style.queries` — GET `UNSPLASH_RANDOM_URL` с `params={"query": q, "orientation": "landscape", "count": 1, "content_filter": "high"}`, `headers={"Authorization": f"Client-ID {key}"}`, `timeout=20`. Не-200/исключение → warning, пропустить запрос. Фото: `urls["regular"]`, скачать `session.get(url, timeout=30)`, открыть `Image.open(BytesIO(content))`, `fit_image`. Кредиты: `user["name"]`, `links["html"]`. Вернуть всё, что удалось (может быть < 3).
- `ensure_backgrounds`: `directory = settings.cache_dir / "backgrounds" / settings.genre`; если `load_background_set` даёт 3 — вернуть (лог `[кэш] использую фоны ...`). Иначе: при `settings.unsplash_key` попробовать `fetch_unsplash`; дополнить локальными вариантами до 3 (нумерация вариантов продолжается, кредиты `None`); при отсутствии ключа/ошибке — 3 локальных. Seed: `int(sha256_text(settings.song)[:8], 16)`. Сохранить и вернуть. Логировать источник (`Unsplash` / `локальные фоны`). Ключ никогда не логировать.

- [ ] **Step 4: Прогнать тесты**

Run: `python -m pytest tests/test_backgrounds.py -q`
Expected: 6 passed. Тест с `monkeypatch.setattr("backgrounds.Image.open", ...)` требует, чтобы модуль импортировал `from PIL import Image` (тогда патчится атрибут `Image.open` глобально — допустимо в тесте; альтернативно патчить `PIL.Image.open`, но тогда сломается генерация фонов; используйте `monkeypatch.setattr("backgrounds._open_image", ...)` и оберните `Image.open` в `_open_image`).

- [ ] **Step 5: Коммит**

```powershell
git add backgrounds.py tests/test_backgrounds.py
git commit -m "feat: Unsplash and local gradient genre backgrounds"
```

---

## Task 9. Видео: кадр с текстом и фоном

**Files:**
- Create: `video_builder.py` (модели, шрифты, кадр)
- Create: `tests/test_video_frame.py`

**Interfaces:**

```python
@dataclass
class VideoSpec:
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

def load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont
def find_line_index(lines: list[LyricsLine], t: float) -> int
def wrap_text(text: str, font, max_width: int, draw: ImageDraw.ImageDraw) -> list[str]
def build_overlay(size: tuple[int, int]) -> Image.Image
class BackgroundAnimator:
    def __init__(self, paths: list[Path], size: tuple[int, int], duration: float): ...
    def frame(self, t: float) -> np.ndarray: ...
def render_frame(spec: VideoSpec, animator: BackgroundAnimator,
                 overlay: Image.Image, t: float) -> np.ndarray
```

- [ ] **Step 1: Написать падающие тесты**

`tests/test_video_frame.py`:

```python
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
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_video_frame.py -q`
Expected: ImportError.

- [ ] **Step 3: Реализовать**

**Шрифт.** `load_font` с `functools.lru_cache`:

```python
FONT_CANDIDATES_BOLD = [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
FONT_CANDIDATES_REGULAR = [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
```

Первый существующий — `ImageFont.truetype(path, size)`; иначе `ImageFont.load_default(size=size)` (Pillow ≥ 10.1). Если ни один шрифт не поддерживает кириллицу — это обнаружится визуально; для теста достаточно `font.getbbox("Привет")`.

**`find_line_index`** — `bisect_right([l.start for l in lines], t) - 1`; до первой строки → `-1`; после последней → `len-1`.

**`wrap_text`** — жадный перенос по словам; если одно слово шире `max_width`, резать посимвольно.

**`build_overlay`** — RGBA `size`; чёрный с построчной альфой: `0 → 170` на высоте 0, плавно к 0 к 30 %; 100 в полосе 38–70 %; к 0 к 82 %; 150 к низу (100 %). Вернуть `Image` RGBA.

**`BackgroundAnimator`:**

- При инициализации открыть каждое изображение, `fit_image` в `(int(w*1.08), int(h*1.08))`, сохранить PIL RGB; `self.seg = duration / 3`, `self.fade = 1.5`.
- `_segment_frame(index, local_p)`: `zoom = 1.0 + 0.06 * local_p`; размер кропа `base_w/zoom × base_h/zoom`; центр сдвигать по X на `±0.02 * base_w * math.sin(local_p * math.pi)`; crop/resize до `size`.
- `frame(t)`: `seg_index = min(int(t / seg), 2)`; если до границы (`seg_index+1`) меньше `fade/2` — смешать кадры текущего и следующего сегмента с `alpha = smoothstep(0.5 - d/fade, 0.5 + d/fade, ...)`; иначе только текущий. Вернуть `np.asarray(img, dtype=np.uint8)`.
- Для `duration <= 0` — `RenderError`.

**`render_frame`:**

- `scale = height / 1080`; базовый кадр — `animator.frame(t)`.
- Наложить overlay через `Image.alpha_composite`.
- Заголовок: `load_font(round(52*scale))`, центр по X, верх `y=64*scale`, белый; артист — `30*scale` на `y=132*scale`, цвет `(205,205,205)`. Пустые строки не рисовать.
- Текст: `center_y = int(height * 0.52)`. Строки: предыдущая `center_y - 130*scale` (шрифт 40), текущая `center_y` (шрифт 52), следующая `center_y + 130*scale` (40). Цвет предыдущей/следующей — `(120,120,120)`. Максимальная ширина — `0.84 * width`.
- Текущая строка: если `line.words` непусты — рисовать слова по одному; слово с `word.start <= t` — цвет `style.accent`, иначе белый. Если слов нет — вся строка цвета `style.accent`. Слова переносить `wrap_text` по тексту строки (для enhanced переносы считать по полному тексту, затем рисовать слова в тех же строках; допустимо разбить `line.text` на слова и сопоставить по индексу).
- До первой строки (`idx == -1`) рисовать только `lines[0]` в позиции следующей; после последней — последнюю как текущую.
- Прогресс-бар: X от `100*scale` до `width-100*scale`, Y `height-60*scale`, высота `5*scale`; фон `(55,55,55)`, заполнение `style.accent` на `t/duration`.
- Кредит: если `credits[min(int(t/duration*3), 2)]` не пуст — шрифт `20*scale`, правый нижний угол с отступом `36*scale`, цвет `(190,190,190)`.
- Вернуть `np.asarray(img, dtype=np.uint8)`.

- [ ] **Step 4: Прогнать тесты**

Run: `python -m pytest tests/test_video_frame.py -q`
Expected: 3 passed.

- [ ] **Step 5: Коммит**

```powershell
git add video_builder.py tests/test_video_frame.py
git commit -m "feat: karaoke frame renderer with word highlighting"
```

---

## Task 10. Видео: сборка MP4

**Files:**
- Modify: `video_builder.py`
- Create: `tests/test_video_build.py`

**Interfaces:**

```python
def build_video(spec: VideoSpec, logger: logging.Logger | None = None) -> Path
```

- [ ] **Step 1: Написать падающий smoke-тест**

`tests/test_video_build.py`:

```python
import wave
from pathlib import Path
import numpy as np
import pytest
from backgrounds import generate_local_backgrounds
from lyrics_sync import parse_lrc
from video_builder import RenderError, VideoSpec, build_video

pytestmark = pytest.mark.slow

def _tone(path: Path, seconds: float = 6.0, rate: int = 44100) -> None:
    t = np.linspace(0, seconds, int(rate * seconds), endpoint=False)
    data = (np.sin(2 * np.pi * 220 * t) * 12000).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate)
        f.writeframes(data.tobytes())

def test_build_six_second_video(tmp_path):
    audio = tmp_path / "audio.wav"; _tone(audio)
    lrc = parse_lrc("[00:00.50]<00:00.50>Тест <00:01.20>караоке\n[00:03.00]Вторая строка\n", 6.0)
    images = generate_local_backgrounds("rock", (1280, 720), seed=7)
    bgs = []
    for i, img in enumerate(images):
        p = tmp_path / f"bg{i}.jpg"; img.save(p); bgs.append(p)
    spec = VideoSpec(audio_path=audio, lyrics=lrc, backgrounds=bgs,
                     credits=[None, None, None], title="Кино", artist="Группа крови",
                     genre="rock", size=(1280, 720), fps=30,
                     output_path=tmp_path / "out" / "karaoke.mp4")
    result = build_video(spec)
    assert result == spec.output_path and result.exists()
    assert result.stat().st_size > 100_000
    from mutagen import File
    assert 5.5 < File(str(result)).info.length < 6.5
    assert not result.with_suffix(".part.mp4").exists()

def test_empty_lyrics_raises(tmp_path):
    spec = VideoSpec(audio_path=tmp_path / "none.wav", lyrics=[], backgrounds=[],
                     credits=[], title="x", artist=None, genre="pop",
                     size=(320, 180), fps=30, output_path=tmp_path / "x.mp4")
    with pytest.raises(RenderError):
        build_video(spec)
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_video_build.py -q -m slow`
Expected: ImportError on `build_video` / `RenderError`.

- [ ] **Step 3: Реализовать `build_video`**

```python
from moviepy import AudioFileClip, VideoClip

duration = probe_duration(spec.audio_path)
if not spec.lyrics:
    raise RenderError("рендер", "нет синхронизированного текста", hint="проверьте lyrics.lrc")
if not spec.backgrounds:
    raise RenderError("рендер", "нет фонов", hint="проверьте cache/backgrounds")
animator = BackgroundAnimator(spec.backgrounds, spec.size, duration)
overlay = build_overlay(spec.size)
clip = VideoClip(lambda t: render_frame(spec, animator, overlay, t), duration=duration)
audio = AudioFileClip(str(spec.audio_path))
clip = clip.with_audio(audio)
part = spec.output_path.with_suffix(".part.mp4")
part.parent.mkdir(parents=True, exist_ok=True)
part.unlink(missing_ok=True)
try:
    clip.write_videofile(str(part), fps=spec.fps, codec="libx264",
                         audio_codec="aac", preset="medium",
                         pixel_format="yuv420p",
                         ffmpeg_params=["-crf", "20", "-movflags", "+faststart"],
                         threads=4)
    if not part.exists() or part.stat().st_size < 1_000_000:
        raise RenderError("рендер", "MP4 не создан или слишком мал", hint="см. лог ffmpeg")
    actual = probe_duration(part)
    if abs(actual - duration) > 2.0:
        raise RenderError("рендер", f"длительность {actual:.1f}с не совпадает с аудио {duration:.1f}с")
    os.replace(part, spec.output_path)
finally:
    clip.close()
    audio.close()
    if part.exists():
        part.unlink(missing_ok=True)
return spec.output_path
```

- Если `write_videofile` бросил исключение — обернуть в `RenderError` с подсказкой `--resolution 720p`; исходное исключение — в лог.
- Прогресс MoviePy (`logger` по умолчанию `"bar"`) выводится в консоль; в `--verbose` можно передать `write_logfile=True`.
- **Не** задавать `logger=None` — пользователь должен видеть прогресс.

- [ ] **Step 4: Прогнать smoke-тест**

Run: `python -m pytest tests/test_video_build.py -q -m slow`
Expected: 2 passed. Первый рендер 6 секунд может занять 20–60 с.

- [ ] **Step 5: Коммит**

```powershell
git add video_builder.py tests/test_video_build.py
git commit -m "feat: MoviePy MP4 builder with atomic output"
```

## Task 11. Кэш, текстовый bundle и оркестрация

**Files:**
- Create: `cache.py`
- Modify: `lyrics_sync.py` (bundle + `ensure_reference_lyrics`)
- Create: `main.py`
- Create: `tests/test_cache.py`, `tests/test_main.py`, `tests/test_pipeline.py`

**Interfaces:**

```python
# cache.py
STAGES = ("download", "lyrics", "separate", "align", "backgrounds", "render")

def song_cache_dir(settings: Settings) -> Path          # cache/<slug>__<hash8>
def load_json(path: Path) -> dict
def save_json(path: Path, data: dict) -> None           # атомарно: tmp + os.replace
def align_key(lang: str, model: str, device: str, enhanced: bool,
              lyrics_txt: Path, vocals: Path) -> str
def render_key(genre: str, resolution: str, fps: int, lyrics_lrc: Path,
               instrumental: Path, backgrounds: Sequence[Path],
               title: str, artist: str | None) -> str
def reset_stage(settings: Settings, stage: str) -> None
def resolve_output_path(settings: Settings, slug: str, genre: str,
                        resolution: str) -> Path

# lyrics_sync.py
@dataclass
class LyricsBundle:
    text: str
    synced_lrc: str | None
    source: str                     # "user" | "lrclib"
    record_id: int | None = None
    track_name: str | None = None
    artist_name: str | None = None

def ensure_reference_lyrics(settings: Settings, track: Track, song_dir: Path,
                            session=None) -> LyricsBundle

# main.py
def build_parser() -> argparse.ArgumentParser
def parse_settings(argv: list[str] | None = None) -> Settings
def ensure_environment(settings: Settings) -> None
def run(settings: Settings) -> Path
def main(argv: list[str] | None = None) -> int
```

- [ ] **Step 1: Написать падающие тесты кэша**

`tests/test_cache.py`:

```python
import pytest
from config import Settings
from cache import align_key, render_key, reset_stage, resolve_output_path, song_cache_dir

def files(tmp_path):
    a = tmp_path / "lyrics.txt"; a.write_text("текст", encoding="utf-8")
    b = tmp_path / "vocals.wav"; b.write_bytes(b"RIFF1")
    return a, b

def test_align_key_depends_on_content(tmp_path):
    lyr, voc = files(tmp_path)
    k = align_key("ru", "small", "cuda", True, lyr, voc)
    assert len(k) == 16 and k == align_key("ru", "small", "cuda", True, lyr, voc)
    voc.write_bytes(b"RIFF2")
    assert align_key("ru", "small", "cuda", True, lyr, voc) != k
    assert align_key("ru", "medium", "cuda", True, lyr, voc) != k

def test_render_key_depends_on_inputs(tmp_path):
    lrc = tmp_path / "lyrics.lrc"; lrc.write_text("[00:01.00]x", encoding="utf-8")
    inst = tmp_path / "instrumental.wav"; inst.write_bytes(b"RIFF")
    bg = tmp_path / "bg.jpg"; bg.write_bytes(b"jpg")
    base = render_key("rock", "1080p", 30, lrc, inst, [bg], "Кино", "Группа крови")
    assert len(base) == 16
    assert render_key("pop", "1080p", 30, lrc, inst, [bg], "Кино", "Группа крови") != base
    assert render_key("rock", "720p", 30, lrc, inst, [bg], "Кино", "Группа крови") != base
    bg.write_bytes(b"jpg2")
    assert render_key("rock", "1080p", 30, lrc, inst, [bg], "Кино", "Группа крови") != base

def test_song_cache_dir_uses_slug_and_hash(tmp_path):
    s = Settings(song="Кино - Группа крови", cache_dir=tmp_path)
    d = song_cache_dir(s)
    assert d.parent == tmp_path and d.name.startswith("kino-gruppa-krovi__") and len(d.name.rsplit("__", 1)[1]) == 8

def test_reset_stage_separate_cascades(tmp_path):
    s = Settings(song="x", cache_dir=tmp_path / "cache")
    d = song_cache_dir(s); d.mkdir(parents=True)
    for name in ("source.mp3", "lyrics.txt", "vocals.wav", "instrumental.wav",
                 "lyrics.lrc", "lyrics.json", "render.json"):
        (d / name).write_bytes(b"x")
    reset_stage(s, "separate")
    assert (d / "source.mp3").exists() and (d / "lyrics.txt").exists()
    for name in ("vocals.wav", "instrumental.wav", "lyrics.lrc", "lyrics.json", "render.json"):
        assert not (d / name).exists()

def test_reset_stage_download_removes_song_dir(tmp_path):
    s = Settings(song="x", cache_dir=tmp_path / "cache")
    d = song_cache_dir(s); d.mkdir(parents=True); (d / "source.mp3").write_bytes(b"x")
    reset_stage(s, "download")
    assert not d.exists()

def test_reset_backgrounds_and_render(tmp_path):
    s = Settings(song="x", genre="rock", cache_dir=tmp_path / "cache")
    bgs = s.cache_dir / "backgrounds" / "rock"; bgs.mkdir(parents=True)
    (bgs / "bg1.jpg").write_bytes(b"x")
    d = song_cache_dir(s); d.mkdir(parents=True); (d / "render.json").write_bytes(b"{}")
    reset_stage(s, "backgrounds")
    assert not bgs.exists() and not (d / "render.json").exists()

def test_resolve_output_path_collisions(tmp_path):
    s = Settings(song="x", output_dir=tmp_path)
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_karaoke.mp4"
    (tmp_path / "song_karaoke.mp4").write_bytes(b"x")
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_rock_karaoke.mp4"
    (tmp_path / "song_rock_karaoke.mp4").write_bytes(b"x")
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_rock_1080p_karaoke.mp4"
    (tmp_path / "song_rock_1080p_karaoke.mp4").write_bytes(b"x")
    assert resolve_output_path(s, "song", "rock", "1080p") == tmp_path / "song_rock_1080p_2_karaoke.mp4"
    explicit = tmp_path / "explicit.mp4"
    s.output_path = explicit
    assert resolve_output_path(s, "song", "rock", "1080p") == explicit
```

- [ ] **Step 2: Запустить — падает**

Run: `python -m pytest tests/test_cache.py -q`
Expected: `ModuleNotFoundError: No module named 'cache'`.

- [ ] **Step 3: Реализовать `cache.py`**

- `align_key`: `sha256_text("|".join(["autolrc", AUTOLRC_VERSION, lang, model, device, str(enhanced), sha256_file(lyrics_txt), sha256_file(vocals)]))[:16]`.
- `render_key`: `sha256_text("|".join(["render", RENDERER_VERSION, genre, resolution, str(fps), sha256_file(lyrics_lrc), sha256_file(instrumental), *[sha256_file(p) for p in backgrounds], title, artist or ""]))[:16]`.
- `reset_stage`:
  - `download` — `shutil.rmtree(song_dir)`.
  - `separate` — удалить `vocals.wav`, `instrumental.wav`, `demucs/`, `lyrics.lrc`, `lyrics.srt`, `lyrics.vtt`, `lyrics.json`, `render.json`; из `meta.json` удалить `align_key`, `render_key`.
  - `lyrics` — удалить `lyrics.txt`, `lyrics_source.json`, `lyrics.synced.lrc`, `lyrics.lrc/.srt/.vtt/.json`, `render.json`; из meta удалить `align_key`, `render_key`, `lang`.
  - `align` — удалить `lyrics.lrc`, `lyrics.srt`, `lyrics.vtt`, `lyrics.json`, `render.json`; из meta удалить `align_key`, `render_key`.
  - `backgrounds` — `shutil.rmtree(settings.cache_dir / "backgrounds" / settings.genre)`; удалить `render.json`.
  - `render` — удалить `render.json`.
  - Неизвестная стадия → `ValueError`.
- `resolve_output_path`: `settings.output_path` → он; иначе `output_dir/<slug>_karaoke.mp4`; если существует — `<slug>_<genre>_karaoke.mp4`; затем `<slug>_<genre>_<resolution>_karaoke.mp4`; затем `<slug>_<genre>_<resolution>_<n>_karaoke.mp4` (`n` с 2). Возвращать первый несуществующий.
- `save_json`: сериализовать `ensure_ascii=False, indent=2`, писать в `<name>.tmp`, `os.replace`; `load_json` отсутствующего/битого файла → `{}`.

- [ ] **Step 4: Реализовать bundle в `lyrics_sync.py`**

```python
def ensure_reference_lyrics(settings, track, song_dir, session=None) -> LyricsBundle:
    if settings.lyrics_path:
        raw = settings.lyrics_path.read_text(encoding="utf-8", errors="replace")
        synced = raw if settings.lyrics_path.suffix.lower() == ".lrc" else None
        text = strip_lrc_tags(raw) if synced else raw
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            raise LyricsNotFoundError("текст", f"файл {settings.lyrics_path} пуст", hint="заполните файл текстом песни")
        return LyricsBundle("\n".join(lines), synced, "user")
    record = fetch_lrclib(track.title, track.artist, track.duration, session=session)
    text = record_reference_text(record)
    return LyricsBundle(text, record.synced_lyrics or None, "lrclib",
                        record.id, record.track_name, record.artist_name)
```

- [ ] **Step 5: Написать падающие тесты `main`**

`tests/test_main.py`:

```python
import pytest
from config import Settings
from main import main, parse_settings
from utils import LyricsNotFoundError

def test_defaults():
    s = parse_settings(["--song", "Кино - Группа крови"])
    assert s.song == "Кино - Группа крови"
    assert s.genre == "pop" and s.resolution == "1080p"
    assert s.whisper_model == "small" and s.device == "auto"
    assert s.fps == 30

def test_required_song():
    with pytest.raises(SystemExit) as exc:
        parse_settings([])
    assert exc.value.code == 2

def test_choices_rejected():
    with pytest.raises(SystemExit):
        parse_settings(["--song", "x", "--genre", "jazz"])

def test_error_is_printed(monkeypatch, capsys):
    def boom(settings): raise LyricsNotFoundError("текст", "не найдено", hint="--lyrics file.txt")
    monkeypatch.setattr("main.run", boom)
    code = main(["--song", "x"])
    err = capsys.readouterr().err
    assert code == 1 and "ОШИБКА [текст]" in err and "--lyrics file.txt" in err

def test_keyboard_interrupt(monkeypatch):
    monkeypatch.setattr("main.run", lambda s: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert main(["--song", "x"]) == 130
```

- [ ] **Step 6: Реализовать `main.py`**

**CLI.** `build_parser`:

- `--song` required; `--artist`; `--genre choices=GENRES default="pop"`; `--lang`; `--lyrics Path`; `--audio Path`;
- `--output-dir Path default=PROJECT_ROOT/"output"`; `--output Path`; `--resolution choices=("1080p","720p") default="1080p"`;
- `--whisper-model choices=("base","small","medium","large-v3") default="small"`;
- `--demucs-model` (свободная строка, default None); `--device choices=("auto","cuda","cpu") default="auto"`;
- `--unsplash-key`; `--cookies-from-browser`; `--force`; `--force-stage choices=STAGES`; `--verbose`;
- `--version action="version" version="karaoke-mvp 0.1"`.

`parse_settings`: `load_env()`; `args = parser.parse_args(argv)`; `Settings(song=args.song, artist=args.artist, ..., unsplash_key=args.unsplash_key or os.getenv("UNSPLASH_ACCESS_KEY"))`.

**`ensure_environment(settings)`:**

- `sys.version_info >= (3, 11)`, иначе `SetupError("окружение", "нужен Python 3.11+", hint="py -3.12 -m venv .venv")`.
- `ensure_ffmpeg(PROJECT_ROOT)`.
- Для `torch`, `demucs`, `autolrc`, `moviepy`, `yt_dlp`, `stable_whisper`: `importlib.util.find_spec(name)`; отсутствует — `SetupError` с командой `pip install -r requirements.txt` (для torch — отдельная подсказка с индексом).
- `load_font(32)` — исключение → `SetupError("окружение", "не найден шрифт с кириллицей")`.
- Лог `Окружение в порядке`.

**`run(settings)` — шесть стадий:**

```python
setup_logging(settings.verbose)
ensure_environment(settings)
if settings.force:
    shutil.rmtree(song_cache_dir(settings), ignore_errors=True)
if settings.force_stage:
    reset_stage(settings, settings.force_stage)

song_dir = song_cache_dir(settings); song_dir.mkdir(parents=True, exist_ok=True)
meta = load_json(song_dir / "meta.json")
if meta and meta.get("schema") != CACHE_SCHEMA:
    logger.warning("Несовместимая схема кэша — пересоздаю %s", song_dir)
    shutil.rmtree(song_dir); song_dir.mkdir(parents=True)
    meta = {}
meta.update({"schema": CACHE_SCHEMA, "query": settings.song, "genre": settings.genre})

# 1/6 download
source = _find_source(song_dir)          # source.mp3/.wav/.flac/.m4a
if settings.audio_path:
    new_hash = sha256_file(settings.audio_path)
    if source and _valid_source(source) and meta.get("local_audio_hash") == new_hash:
        track = _track_from_meta(meta, source)
        logger.info("[кэш] использую аудио %s", source)
    else:
        track = download_track(settings, song_dir, logger)
        meta["local_audio_hash"] = new_hash
else:
    if source and _valid_source(source) and meta.get("video_id"):
        track = _track_from_meta(meta, source)
        logger.info("[кэш] использую аудио %s", source)
    else:
        track = download_track(settings, song_dir, logger)

# Любая смена фактической дорожки (локальный файл или другое видео) каскадно
# сбрасывает стемы, тайминги и рендер, но не трогает lyrics.txt.
new_source_hash = sha256_file(track.source_path)
if meta.get("source_hash") not in (None, new_source_hash):
    _invalidate_after_source_change(song_dir, meta)
meta["source_hash"] = new_source_hash
# после новой загрузки: meta.update(title/artist/duration/video_id/source_path); write download_info.json
# если title/artist/duration изменились — удалить lyrics.* и render.*
save_json(song_dir / "meta.json", meta)

# 2/6 lyrics
lyrics_txt = song_dir / "lyrics.txt"
if not lyrics_txt.exists() or not lyrics_txt.read_text(...).strip():
    bundle = ensure_reference_lyrics(settings, track, song_dir)
    lyrics_txt.write_text(bundle.text + "\n", encoding="utf-8")
    if bundle.synced_lrc:
        (song_dir / "lyrics.synced.lrc").write_text(bundle.synced_lrc, encoding="utf-8")
    save_json(song_dir / "lyrics_source.json", {...})
else:
    bundle = None
lang = settings.lang or meta.get("lang") or detect_language(lyrics_txt.read_text(...))
meta["lang"] = lang; save_json(...)

# 3/6 separate
vocals = song_dir / "vocals.wav"; instrumental = song_dir / "instrumental.wav"
if not (_valid_source(vocals) and _valid_source(instrumental)):
    device = resolve_device(settings.device)
    separate(source, song_dir, device=device, model=settings.demucs_model,
             project_root=PROJECT_ROOT, logger=logger)
    meta["device"] = device
else:
    logger.info("[кэш] использую стемы")
device = meta.get("device") or resolve_device(settings.device)

# 4/6 align
a_key = align_key(lang, settings.whisper_model, device, True, lyrics_txt, vocals)
lrc_path = song_dir / "lyrics.lrc"
if not (lrc_path.exists() and meta.get("align_key") == a_key
        and read_lrc(lrc_path, probe_duration(vocals))):
    synced = song_dir / "lyrics.synced.lrc"
    align_with_fallback(vocals, lyrics_txt, song_dir, title=track.title, artist=track.artist,
                        lang=lang, model=settings.whisper_model, device=device,
                        project_root=PROJECT_ROOT,
                        synced_lrc=synced if synced.exists() else None,
                        logger=logger)
    meta["align_key"] = a_key
else:
    logger.info("[кэш] использую тайминги")

# 5/6 backgrounds
backgrounds = ensure_backgrounds(settings, logger)

# 6/6 render
r_key = render_key(settings.genre, settings.resolution, settings.fps, lrc_path,
                   instrumental, list(backgrounds.paths), track.title, track.artist)
render_meta = load_json(song_dir / "render.json")
if render_meta.get("key") == r_key and Path(render_meta.get("path", "")).exists():
    logger.info("[кэш] готовое видео: %s", render_meta["path"])
    return Path(render_meta["path"])
out = resolve_output_path(settings, song_slug(track.title, track.artist),
                          settings.genre, settings.resolution)
spec = VideoSpec(audio_path=instrumental, lyrics=read_lrc(lrc_path, probe_duration(instrumental)),
                 backgrounds=backgrounds.paths, credits=backgrounds.credits,
                 title=track.title, artist=track.artist, genre=settings.genre,
                 size=settings.size, fps=settings.fps, output_path=out)
build_video(spec, logger)
save_json(song_dir / "render.json", {"key": r_key, "path": str(out),
                                     "genre": settings.genre,
                                     "resolution": settings.resolution})
save_json(song_dir / "meta.json", meta)
logger.info("Готово: %s", out)
return out
```

Вспомогательные функции держать приватными в `main.py`: `_find_source`, `_valid_source` (существует + `probe_duration > 0`), `_track_from_meta`, `_invalidate_after_source_change` (удалить `vocals.wav`, `instrumental.wav`, `demucs/`, `lyrics.lrc/.srt/.vtt/.json`, `render.json`; не трогать `lyrics.txt`).

**`main`:**

```python
def main(argv=None) -> int:
    try:
        settings = parse_settings(argv)
        run(settings)
        return 0
    except KaraokeError as exc:
        print(f"ОШИБКА [{exc.stage}]: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"Подсказка: {exc.hint}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Прервано пользователем", file=sys.stderr)
        return 130
```

- [ ] **Step 7: Прогнать тесты `main` и `cache`**

Run: `python -m pytest tests/test_cache.py tests/test_main.py -q`
Expected: все зелёные.

- [ ] **Step 8: Написать тест идемпотентного пайплайна**

`tests/test_pipeline.py` — с `tmp_path` и подменой функций в `main`:

- `ensure_environment` → no-op.
- `download_track` → пишет `source.wav` (1 с реального тона через `wave`), возвращает `Track("Группа крови", "Кино", 1.0, path)`; счётчик вызовов.
- `ensure_reference_lyrics` → `LyricsBundle("Привет\nВторой", "[00:00.10]Привет\n[00:00.50]Второй\n", "lrclib")`; счётчик.
- `separate` → пишет `vocals.wav`/`instrumental.wav` (1 с тона); счётчик.
- `align_with_fallback` → пишет `lyrics.lrc` с таймингами; возвращает путь; счётчик.
- `ensure_backgrounds` → если `load_background_set(dir)` возвращает 3 фона, вернуть их без счётчика; иначе сгенерировать, сохранить через `save_background_set` в `settings.cache_dir/backgrounds/genre` и увеличить счётчик генерации.
- `build_video` → создаёт файл `spec.output_path` с байтами; счётчик; возвращает путь.
- Первый `run(settings)` вызывает download/lyrics/separate/align/build по одному разу, генерирует фоны один раз и возвращает MP4.
- Второй `run(settings)` не вызывает download/lyrics/separate/align/build (счётчики не изменились), `ensure_backgrounds` может быть вызван, но генерации нет; возвращается тот же путь.
- `reset_stage(settings, "separate")` → третий `run` заново вызывает `separate`, `align_with_fallback`, `build_video`, но не `download_track` и не `ensure_reference_lyrics`.

Settings в тесте: `song="Кино - Группа крови"`, `cache_dir=tmp_path/"cache"`, `output_dir=tmp_path/"output"`, `genre="rock"`, `fps=12`, `resolution="720p"`. Все подмены — через `monkeypatch.setattr("main.<name>", fake)`.

- [ ] **Step 9: Прогнать весь набор (кроме slow/network) и закоммитить**

Run: `python -m pytest -q -m "not slow and not network"`
Expected: все зелёные.

```powershell
git add cache.py main.py lyrics_sync.py tests/test_cache.py tests/test_main.py tests/test_pipeline.py
git commit -m "feat: orchestration pipeline with stage cache and force controls"
```

## Task 12. README, контрактный прогон и приёмка

**Files:**
- Create: `README.md`
- Modify: `docs/superpowers/specs/2026-12-12-karaoke-mvp-design.md` (статус)

- [ ] **Step 1: Написать README**

Структура и обязательное содержание:

1. **Название и одно предложение:** «Локальный CLI: название песни → караоке-MP4 с инструменталом, синхронизированным текстом и жанровым фоном».
2. **Возможности:** YouTube-поиск, LRCLIB/свой текст, Demucs, autolrc + enhanced LRC, Unsplash или локальные фоны, кэш, 1080p/720p.
3. **Требования:** Windows 10/11, Python 3.11–3.12 (проверено на 3.12), ffmpeg, ~5 ГБ на веса и зависимости, GPU опционально.
4. **Установка:**
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -U pip
   pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu124
   pip install -r requirements.txt
   ```
   Отдельно: CPU-вариант torch (`.../whl/cpu`), проверка `python -c "import torch; print(torch.cuda.is_available())"`.
5. **ffmpeg:** `winget install Gyan.FFmpeg` **или** ничего не делать — `imageio-ffmpeg` подставит бинарник в `.bin/ffmpeg.exe` автоматически.
6. **Unsplash (опционально):** скопировать `.env.example` в `.env`, вписать `UNSPLASH_ACCESS_KEY`; без ключа используются локальные градиенты. Ссылка на `https://unsplash.com/developers`.
7. **Быстрый старт:**
   ```powershell
   python main.py --song "Кино - Группа крови" --genre rock --lang ru
   ```
   Результат: `output/kino-gruppa-krovi_karaoke.mp4`.
8. **Примеры:** свой текст `--lyrics my.txt`, локальное аудио `--audio track.mp3`, 720p `--resolution 720p`, повтор с `--force-stage separate`, `--force`.
9. **Таблица опций** — полностью из раздела 11 дизайна.
10. **Как это работает:** схема шести стадий, что кэшируется в `cache/<slug>__<hash>/`, что глобальные фоны лежат в `cache/backgrounds/<genre>/`.
11. **Типичные ошибки и решения:**

   | Симптом | Что делать |
   |---|---|
   | `yt-dlp` не качает | обновить yt-dlp, `--cookies-from-browser chrome`, `--audio` |
   | «текст не найден» | указать `--lyrics файл.txt` или `--lang` |
   | CUDA out of memory | автоматический fallback уже есть; ускорить: `--device cpu --whisper-model small` |
   | Нет ffmpeg | `winget install Gyan.FFmpeg` или переустановить `imageio-ffmpeg` |
   | Очень долгий рендер | `--resolution 720p` |
   | Нет фонов Unsplash | проверить ключ/лимит; без ключа локальные фоны работают всегда |

12. **Первый запуск:** предупредить, что Demucs и Whisper скачают веса (сотни МБ–ГБ) в `~/.cache/torch` и `~/.cache/whisper`.
13. **Тесты:** `python -m pytest -q -m "not slow and not network"`; smoke-рендер `python -m pytest tests/test_video_build.py -q -m slow`.
14. **Права:** инструмент предназначен только для контента, на который у пользователя есть права; скачивание с YouTube и использование текстов — ответственность пользователя.
15. **Ограничения MVP:** нет GUI, пакетной обработки, смены тональности, автоопределения жанра; качество разделения зависит от Demucs.

- [ ] **Step 2: Обновить статус дизайна**

В `docs/superpowers/specs/2026-12-12-karaoke-mvp-design.md` заменить `Статус: на утверждении` на `Статус: утверждён 2026-12-12`.

- [ ] **Step 3: Контрактная проверка autolrc на реальном фрагменте**

Сначала должен быть хотя бы один успешный запуск пайплайна (шаг 5). Затем:

```powershell
New-Item -ItemType Directory -Force tmp | Out-Null
$songDir = Get-ChildItem cache -Directory | Where-Object { Test-Path (Join-Path $_.FullName "vocals.wav") } | Select-Object -First 1
ffmpeg -y -ss 20 -t 10 -i "$($songDir.FullName)\vocals.wav" -ar 44100 tmp\excerpt.wav
python -m scripts.contract_check --audio tmp\excerpt.wav --lyrics "$($songDir.FullName)\lyrics.txt" --outdir tmp\contract --lang ru --model small
```

Expected: код 0; в `tmp/contract` есть `lyrics.lrc`, `lyrics.json`, `lyrics.srt`, `lyrics.vtt`; LRC содержит тайминги; JSON содержит `average_confidence`. Если код 1 — зафиксировать расхождение контракта в `docs/` и поправить `lyrics_sync.align_lyrics`/`read_alignment_report` до приёмки.

- [ ] **Step 4: Unit-тесты**

```powershell
python -m pytest -q -m "not slow and not network"
python -m pytest tests/test_video_build.py -q -m slow
```

Expected: всё зелёное, без сетевых вызовов в быстром наборе.

- [ ] **Step 5: Ручная приёмка на реальной песне**

1. **Полный прогон:**
   ```powershell
   python main.py --song "Кино - Группа крови" --genre rock --lang ru
   ```
   Expected: скачивание → LRCLIB → Demucs → autolrc → фоны → рендер; в конце путь к MP4; файл открывается, инструментал без вокала, текст синхронизирован, фон тёмный «рок», титры названия/артиста есть. Первый запуск долгий (веса + Demucs + Whisper).

2. **Повторный запуск:**
   ```powershell
   python main.py --song "Кино - Группа крови" --genre rock --lang ru
   ```
   Expected: в логе `[кэш] использую ...` для аудио, стемов, таймингов; возвращается тот же путь; Demucs и Whisper не запускаются; рендер тоже пропускается, если видео на месте.

3. **Текст не найден — ошибка до Demucs:**
   ```powershell
   ffmpeg -y -f lavfi -i sine=frequency=440:duration=3 tmp\tone.wav
   python main.py --song "Несуществующая песня 123456789" --artist "Никто" --audio tmp\tone.wav --genre pop
   ```
   Expected: код 1, `ОШИБКА [текст]`, подсказка про `--lyrics`; в папке кэша этой песни нет `vocals.wav` (Demucs не запускался).

4. **Без Unsplash-ключа:**
   Убедиться, что `UNSPLASH_ACCESS_KEY` не задан; удалить `cache\backgrounds\rock`; выполнить:
   ```powershell
   python main.py --song "Кино - Группа крови" --genre rock --lang ru --force-stage backgrounds
   ```
   Expected: фоны пересозданы локально, `credits.json` с `null`, видео перерендерено, ошибок нет.

5. **Точечный сброс:**
   ```powershell
   python main.py --song "Кино - Группа крови" --genre rock --lang ru --force-stage separate
   ```
   Expected: в логе есть разделение, выравнивание и рендер; нет повторного скачивания и запроса LRCLIB.

6. **720p:**
   ```powershell
   python main.py --song "Кино - Группа крови" --genre rock --lang ru --resolution 720p
   ```
   Expected: второй файл (суффикс `_720p` или `_rock_720p`) либо быстрый рендер; разрешение 1280×720 проверяется в свойствах файла.

- [ ] **Step 6: Коммит**

```powershell
git add README.md docs/superpowers/specs/2026-12-12-karaoke-mvp-design.md
git commit -m "docs: Russian README and acceptance checklist"
```

---

## Definition of done

- [ ] Все задачи 1–12 выполнены, коммиты на месте.
- [ ] `python -m pytest -q -m "not slow and not network"` — зелёный.
- [ ] `python -m pytest tests/test_video_build.py -q -m slow` — зелёный.
- [ ] Контрактная проверка autolrc на 10-секундном фрагменте — код 0.
- [ ] Пункты 1–6 ручной приёмки пройдены; повторный запуск не пересчитывает тяжёлые стадии.
- [ ] README позволяет поставить проект с нуля на Windows с Python 3.12.
- [ ] В репозитории нет `.env`, ключей, `cache/`, `output/`, весов моделей.

## Заметки для исполнителя

- Не менять порядок стадий: текст ищется до Demucs, чтобы не тратить минуты на разделение при отсутствии текста.
- Любая новая стадия или поле `Settings` должны попасть в `meta.json`/`render.json` и в тесты инвалидации.
- Если реальный `autolrc 0.3.2` пишет отчёт не в `<output>.json`, а в другое место — поправить `read_alignment_report` и `align_lyrics`, не меняя остальной пайплайн.
- Если `moviepy 2.2.1` не принимает `pixel_format` в `write_videofile`, передать `-pix_fmt yuv420p` через `ffmpeg_params`; сигнатура остаётся прежней.
- Все пользовательские тексты ошибок — по-русски, с конкретным действием, а не «что-то пошло не так».

