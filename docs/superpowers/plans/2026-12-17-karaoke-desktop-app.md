# Karaoke Desktop App (PySide6) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Заменить консольный сценарий запуска на отдельное окно PySide6 с тёмным дизайном, логотипом и файлом запуска `Караоке.exe` без консоли.

**Architecture:** `app.py` — один Qt-модуль: чистые функции разбора логов/валидации + `KaraokeWindow` + фоновый воркер, вызывающий `main.execute(argv)`. Логотип генерируется скриптом в `assets/`; `Караоке.exe` — крошечный C#-лаунчер, стартующий `pythonw.exe app.py`. Ядро пайплайна не меняется, кроме маркеров этапов `[k/6]` в логах.

**Tech Stack:** Python 3.12, PySide6-Essentials (QtWidgets/QtGui/QtCore), Pillow, csc.exe (.NET Framework 4.x), pytest + QT_QPA_PLATFORM=offscreen.

**Spec:** `docs/superpowers/specs/2026-12-17-karaoke-desktop-app-design.md`

## Global Constraints

- Windows 11, PowerShell; тесты `.venv\Scripts\python.exe -m pytest` из корня.
- `requirements.txt`: добавить `PySide6-Essentials>=6.8`; не удалять существующие строки.
- CLI (`main.py`), `Караоке.cmd`, `launcher.py` продолжают работать как раньше; прежние 103 быстрых + 2 slow теста зелёные.
- Тёмная палитра: фон `#12101C→#1B1630`, карточки `#1E1A30`, рамки `#2E2848`, текст `#F5F3FF`, приглушённый `#A39BC0`, акцент-градиент `#8B5CF6→#EC4899`; шрифт Segoe UI.
- Логотип: круглый градиент `#7C3AED→#EC4899→#F97316`, белый микрофон + звуковые волны; `assets/logo.png` 512×512 RGBA, `assets/logo.ico` размеры 16/24/32/48/64/128/256.
- Имена в коде/файлах — латиницей; пользовательские строки — по-русски.
- `app.py` должен работать под `pythonw.exe` (sys.stdout/stderr могут быть `None`).
- Коммиты после каждой задачи.

## Review Focus

- Запуск под `pythonw` без консоли: `sys.stdout`/`sys.stderr` = None не должны ронять приложение до подмены потоков.
- `setup_logging(force=True)` внутри `main.run` не должен «съедать» перехват логов в GUI.
- Прогресс/лог MoviePy (`\r`, `frame_index: N%`) не должен засорять поле лога и вешать UI.
- Повторный запуск после ошибки/успеха: кнопка снова активна, результат/ошибка обновляются.
- Валидация пустого названия и несуществующих путей; закрытие окна во время работы не вешает процесс.

---

### Task 1: PySide6 + логотип и ассеты

**Files:**
- Modify: `requirements.txt`
- Create: `scripts/make_logo.py`, `assets/logo.png`, `assets/logo.ico`, `tests/test_assets.py`

**Interfaces:**
- Produces: `scripts/make_logo.py` с `main(output_dir: Path = Path("assets")) -> None`; ассеты `assets/logo.png`, `assets/logo.ico`.

- [ ] **Step 1: Установить зависимость и записать в requirements**
  Run: `.\.venv\Scripts\python.exe -m pip install "PySide6-Essentials>=6.8"`; добавить строку `PySide6-Essentials>=6.8` в `requirements.txt`.
- [ ] **Step 2: Тест ассетов (RED)**: `tests/test_assets.py`:
  `test_logo_png_exists_and_rgba`: файл есть, `Image.open(...).size == (512, 512)`, mode `RGBA`.
  `test_logo_ico_has_multiple_sizes`: `img.info`/`ico.sizes()` содержит `(256,256)`, `(48,48)`, `(16,16)`.
  `test_assets_are_not_empty`: размер > 5 КБ.
  Run: `.\.venv\Scripts\python.exe -m pytest tests/test_assets.py -q` → FAIL (нет файлов).
- [ ] **Step 3: Реализовать `scripts/make_logo.py`**: суперсэмплинг ×4 (холст 2048); numpy-градиент по диагонали, круглая маска, белый микрофон (капсула с прорезями, дуга-держатель, ножка, основание) и 2–3 дуги звуковой волны справа; `Image.LANCZOS` до 512; сохранить `logo.png` и `logo.ico` (`sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)]`). Запустить скрипт.
- [ ] **Step 4: GREEN**: `.\.venv\Scripts\python.exe -m pytest tests/test_assets.py -q` → 3 passed.
- [ ] **Step 5: Commit**: `git add requirements.txt scripts/make_logo.py assets/logo.png assets/logo.ico tests/test_assets.py && git commit -m "feat: app logo assets and PySide6 dependency"`.

### Task 2: Маркеры этапов `[k/6]` в логах `main.run`

**Files:**
- Modify: `main.py` (в начале каждой из шести стадий в `run()`)
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `main.run`, фикстура `pipeline` из `tests/test_pipeline.py`.
- Produces: лог-строки `[1/6] Аудио: поиск или скачивание`, `[2/6] Текст песни`, `[3/6] Отделение вокала (Demucs)`, `[4/6] Синхронизация текста (autolrc)`, `[5/6] Жанровые фоны`, `[6/6] Сборка видео (MoviePy)`.

- [ ] **Step 1: Тест (RED)**: `test_pipeline_logs_stage_markers(tmp_path, pipeline, caplog)` — `caplog.set_level(logging.INFO, logger="karaoke")`; `run(settings)`; для `k` в 1..6 `assert f"[{k}/6]" in caplog.text`; второй `run(settings)` тоже содержит все маркеры.
- [ ] **Step 2: RED**: `.\.venv\Scripts\python.exe -m pytest tests/test_pipeline.py::test_pipeline_logs_stage_markers -q` → FAIL.
- [ ] **Step 3: Добавить `logger.info("[k/6] ...")` в начало каждой стадии `run()`** (до проверок кэша).
- [ ] **Step 4: GREEN**: тест + весь `tests/test_pipeline.py` зелёные.
- [ ] **Step 5: Commit**: `git add main.py tests/test_pipeline.py && git commit -m "feat: log pipeline stage markers"`.

### Task 3: Чистая логика `app.py`

**Files:**
- Create: `app.py` (пока только чистые функции/классы), `tests/test_app_logic.py`

**Interfaces:**
- Produces (в `app.py`):
  - `STAGE_LABELS: tuple[str, ...]` = `("Аудио", "Текст", "Вокал", "Тайминги", "Фон", "Видео")`
  - `stage_index_from_line(line: str) -> int | None` — regex `\[(\d)/6\]`, валидные 1..6 → 0..5, иначе `None`.
  - `render_percent_from_line(line: str) -> int | None` — regex `frame_index:\s*(\d{1,3})%` → 0..100, иначе `None`.
  - `validate_inputs(song: str) -> str | None` — пустое/пробельное название → «Введите название песни.»; иначе `None`.
  - `class LogStream`: `__init__(self, on_line, on_percent=None)`; `write(self, text: str) -> int`, `flush(self) -> None`; буферизует по `\n`/`\r`; строки с `frame_index:`/`chunk:` не отдаёт в `on_line`, а проценты — в `on_percent`; пустые/пробельные строки и tqdm-шум пропускает; остальные строки `on_line(line.rstrip())`.
- Consumes: `launcher.build_argv`.

- [ ] **Step 1: Тесты (RED)** в `tests/test_app_logic.py`: разбор `[3/6]` → 2 и `None` для `[9/6]`/без маркера; `frame_index: 45%` → 45, `chunk: 10%` → None; `validate_inputs("  ")`/`validate_inputs("x")`; `LogStream`: `"a\nb\n"` → две строки; `"\rframe_index: 10%\rframe_index: 55%|##\n"` → `on_line` пусто, `on_percent` получил 10 и 55; `"chunk: 20%|#\n"` не попадает в `on_line`; несколько `write` складывают строку.
- [ ] **Step 2: RED**: `.\.venv\Scripts\python.exe -m pytest tests/test_app_logic.py -q` → FAIL (нет `app`).
- [ ] **Step 3: Реализовать функции/класс выше** (без импорта Qt на верхнем уровне модуля не обязательно, но `app.py` импортирует PySide6; для тестов логики ок — Qt доступен).
- [ ] **Step 4: GREEN**: `.\.venv\Scripts\python.exe -m pytest tests/test_app_logic.py -q` → все passed.
- [ ] **Step 5: Commit**: `git add app.py tests/test_app_logic.py && git commit -m "feat: GUI log and stage parsing helpers"`.

### Task 4: Окно PySide6, дизайн, воркер

**Files:**
- Modify: `app.py` (добавить Qt-виджеты, QSS, `KaraokeWindow`, `main(argv)`; `if __name__ == "__main__"`).
- Create: `tests/test_gui.py`, `docs/app-preview.png` (генерируется offscreen).

**Interfaces:**
- Produces: `class KaraokeWindow(QMainWindow)`:
  - атрибуты `song_edit`, `artist_edit` (в блоке «Свои материалы» или рядом), `genre_buttons: dict[str, QPushButton]`, `lang_combo: QComboBox`, `resolution_buttons: dict[str, QPushButton]`, `lyrics_path: Path | None`, `audio_path: Path | None`, `start_button`, `stage_labels: list[QLabel]`, `progress_bar`, `log_view`, `error_label`, `result_card`, `result_path_label`, `open_button`, `folder_button`, `execute_fn` (по умолчанию `main.execute`).
  - `_collect_argv() -> list[str]` — `launcher.build_argv(...)` из состояния виджетов (`lang`: None для «Авто», иначе `ru`/`en`; `genre`: выбранный чип; `resolution`: 720p/1080p; пути — выбранные файлы).
  - `_on_start() -> None` — валидация; при ошибке показать в `error_label`; иначе блокировать форму, сбросить этапы/прогресс/лог/результат, запустить daemon-поток `_worker(argv)`.
  - `_worker(argv)`: `sys.stdout`/`sys.stderr` → `LogStream`, вызывать `self.execute_fn(argv)`, emit-сигналы `log_line(str)`, `stage_changed(int)`, `render_progress(int)`, `finished(int, object)`, `failed(str)`; восстановить потоки; неожиданные исключения → `failed`.
  - `_on_finished(code, path)`: разблокировать, этапы done, показать карточку результата с путём; code != 0 → если `error_label` пуст, показать «Не удалось создать видео (см. лог).».
  - `_on_failed(message)`: разблокировать, показать ошибку, отметить текущий этап error.
  - `main(argv=None) -> int`: создать QApplication, применить QSS, показать окно, вернуть `app.exec()`.
- QSS: тёмная палитра из Global Constraints; карточки `QFrame#card`; кнопка `QPushButton#primary` с градиентом; чипы `QPushButton#chip:checked`; `QLabel[state="active"|"done"|"error"]`; `QProgressBar` с градиентным chunk; `QPlainTextEdit#log`; `QLabel#error` красный `#FB7185`; `QFrame#resultCard`.
- Иконка окна — `assets/logo.ico`; логотип в шапке — `assets/logo.png` 56×56.

- [ ] **Step 1: Тесты (RED)** в `tests/test_gui.py`: `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")` до импорта PySide6; сессионная фикстура `qapp`. Тесты:
  - `test_window_defaults_and_collect_argv`: окно; по умолчанию выбран `pop` и `1080p`, язык Авто; установить `song_edit.setText("Кино - Группа крови")`, кликнуть чип `rock`, выбрать `ru`, `720p` → `_collect_argv() == ["--song","Кино - Группа крови","--genre","rock","--resolution","720p","--lang","ru"]`.
  - `test_empty_song_shows_error`: `_on_start()` без названия → `error_label.text() == "Введите название песни."`, воркер не запускался (фейковый `execute_fn` не вызывался).
  - `test_log_line_advances_stages`: `_on_log_line("[4/6] Синхронизация...")` → этапы 0..2 `done`, 3 `active`.
  - `test_finished_success_shows_result`: `execute_fn` мгновенно возвращает `(0, Path("/tmp/out.mp4"))`; после `_on_start()` дождаться `finished` (QSignalSpy или `QTest.qWait`/цикл `processEvents` до флага) → `result_card.isVisible()`/`isHidden()==False`, `result_path_label.text()` содержит путь, кнопки активны.
  - `test_finished_error_shows_message`: `execute_fn` возвращает `(1, None)` → карточка результата скрыта, `error_label` не пуст, кнопка «Создать» снова активна.
  - `test_unexpected_worker_exception`: `execute_fn` бросает `RuntimeError("бум")` → `error_label` содержит «бум», UI разблокирован.
  - `test_window_icon_and_title`: `window.windowTitle() == "Караоке"`, `not window.windowIcon().isNull()`.
  - `test_preview_rendered`: `window.grab().save("docs/app-preview.png")` (сохранить как артефакт, не ассерт).
- [ ] **Step 2: RED**: `.\.venv\Scripts\python.exe -m pytest tests/test_gui.py -q` → FAIL (нет `KaraokeWindow`).
- [ ] **Step 3: Реализовать окно/дизайн/воркер** по спецификации выше.
- [ ] **Step 4: GREEN**: `.\.venv\Scripts\python.exe -m pytest tests/test_gui.py tests/test_app_logic.py -q` → all passed. Сгенерировать `docs/app-preview.png` и визуально проверить.
- [ ] **Step 5: Полный быстрый набор**: `.\.venv\Scripts\python.exe -m pytest -q -m "not slow and not network"` → все passed.
- [ ] **Step 6: Commit**: `git add app.py tests/test_gui.py docs/app-preview.png && git commit -m "feat: PySide6 karaoke desktop window"`.

### Task 5: `Караоке.exe`, README, проверка

**Files:**
- Create: `scripts/KaraokeLauncher.cs`, `scripts/build_launcher.ps1`, `Караоке.exe` (артефакт сборки)
- Modify: `README.md`

**Interfaces:**
- Produces: `Караоке.exe` (winexe, иконка из `assets/logo.ico`); запускает `.venv\Scripts\pythonw.exe app.py` (fallback `.venv\Scripts\python.exe`; если нет — MessageBox с текстом «Не найден .venv...»).

- [ ] **Step 1: `scripts/KaraokeLauncher.cs`**: найти папку exe (`Assembly.GetExecutingAssembly().Location`), выбрать `pythonw.exe`/`python.exe` в `.venv\Scripts`, `ProcessStartInfo` с `app.py` и `WorkingDirectory = dir`, `UseShellExecute=false`, `CreateNoWindow=true`; при ошибке — `MessageBox.Show` (нужна ссылка `System.Windows.Forms`).
- [ ] **Step 2: `scripts/build_launcher.ps1`**: вызвать `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:winexe /optimize+ /r:System.Windows.Forms.dll /win32icon:assets\logo.ico /out:Караоке.exe scripts\KaraokeLauncher.cs`; проверить `$LASTEXITCODE -eq 0` и существование `Караоке.exe`. Запустить скрипт.
- [ ] **Step 3: Проверка**: запустить `Караоке.exe`, через 3–5 с убедиться, что процесс `pythonw` с `app.py` жив (и завершить его); запуск `Караоке.exe` при временно переименованном `.venv` не проверять вручную — покрыто кодом. Проверить, что `Караоке.cmd` и `python main.py --version` работают.
- [ ] **Step 4: README**: новый раздел «Приложение (двойной клик)» в начале: `Караоке.exe`, скриншот `docs/app-preview.png`, описание элементов окна; `Караоке.cmd` и `python main.py` — как консольные варианты. Установка: `pip install -r requirements.txt` теперь ставит PySide6.
- [ ] **Step 5: Финал**: `.\.venv\Scripts\python.exe -m pytest -q -m "not slow and not network"` → все passed; `.\.venv\Scripts\python.exe -m pytest tests/test_video_build.py -q -m slow` → 2 passed (если время позволяет); `git status` чистый.
- [ ] **Step 6: Commit**: `git add scripts/KaraokeLauncher.cs scripts/build_launcher.ps1 Караоке.exe README.md && git commit -m "feat: Karaoke.exe launcher and desktop app docs"`.
