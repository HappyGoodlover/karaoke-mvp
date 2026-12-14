# Karaoke MVP — дизайн

Дата: 2026-12-12
Статус: утверждён 2026-12-12
Проект: `karaoke-mvp`

## 1. Зачем

Нужен локальный CLI-инструмент, который из названия песни делает готовый караоке-видеофайл:
инструментал + синхронизированный текст + фон, подобранный под жанр. Задача — не написать
модели с нуля, а оркестрировать проверенные инструменты в один предсказуемый пайплайн
с кэшем и понятными ошибками.

Целевой пользователь — один человек на Windows 11 с GTX 1070, который хочет получить
MP4 одной командой и не разбираться в каждом этапе.

## 2. Пользовательский сценарий

```powershell
python main.py --song "Кино - Группа крови" --genre rock --lang ru
```

Результат:

```text
output/kino-gruppa-krovi_karaoke.mp4
```

В видео: инструментал из Demucs, текст с подсветкой текущей строки/слов, фон в тёмной
«рок»-палитре, название и исполнитель, прогресс-бар, титры фото (если Unsplash).

Повторный запуск с теми же параметрами не скачивает и не разделяет аудио заново.
`--force` пересобирает всё.

## 3. Границы

### Goals

- Один CLI-запуск: поиск/скачивание → тексты → Demucs → выравнивание → фон → MP4.
- Кэш всех дорогих стадий; повторный запуск продолжает с места остановки.
- Понятные сообщения о текущем этапе и об ошибке с подсказкой, что делать.
- Жанровые фоны: Unsplash при наличии ключа, локальная генерация при его отсутствии.
- Русский и английский текст; язык задаётся `--lang`, иначе определяется по письменности.
- 1080p MP4 (H.264/AAC), опционально 720p для скорости.
- Работа без платных API и без обязательного Unsplash-ключа.

### Non-goals

- GUI, веб-сервис, пакетная обработка альбомов.
- Собственная база текстов или генерация текста нейросетью.
- Изменение тональности/темпа (как в darkkaraoke), вертикальное видео, 4K.
- Идеальное качество разделения: Demucs — лучшее доступное, но не студийный мастер.
- Автоматическое определение жанра ML-моделью. Жанр — выбор пользователя.
- Публикация, обход авторских прав, встраивание ключей.

### Anti-goals

- Молча выдать плохой результат: при низкой уверенности выравнивания — предупредить.
- Пересчитывать Demucs/Whisper при каждом запуске.
- Тянуть мёртвые зависимости (Spleeter на Python 3.12, py-roller на Windows без компилятора).
- Зависеть от 0-star репозитория darkkaraoke.
- Хранить ключи в репозитории или логах.

## 4. Ограничения среды

- Windows 10/11, Python 3.12.10 (диапазон 3.11–3.12, который поддерживает `autolrc-tools`).
- GPU: NVIDIA GTX 1070, 8 ГБ VRAM. CUDA желательна, но пайплайн обязан работать на CPU.
- `ffmpeg`, `torch`, `demucs` изначально не установлены; `winget` доступен.
- Первый запуск скачивает веса Demucs и Whisper (сеть, сотни МБ).
- YouTube может блокировать загрузку; LRCLIB может не иметь нужной песни.
- Скачивание с YouTube и тексты песен — ответственность пользователя; README содержит
  предупреждение об использовании только того контента, на который есть права.

## 5. Подходы

### A. Demucs 4.1 + autolrc-tools 0.3.2 + LRCLIB + MoviePy 2.2 — выбран

- Demucs 4.1.0 (июль 2026) ставится на Python 3.12, не требует torchaudio.
- `autolrc-tools` — реальный pip-пакет с CLI `autolrc align`; принимает аудио + txt,
  поддерживает `--lang ru`, `--enhanced-lrc` (пословные тайминги), `--json-report`
  с оценкой уверенности. Чистый Python, нормально ставится на Windows.
- LRCLIB — бесплатный API без ключа, отдаёт `plainLyrics` и `syncedLyrics`; покрытие
  русских песен проверено.
- MoviePy 2.2.1 — актуальная версия, ставится колесом, использует Pillow (без ImageMagick).

### B. py-roller — отклонён для MVP

Пакет существует (0.11.0), но: публикуется только sdist, требует C++17-компилятор;
фиксированный Whisper large-v3; языковые профили `en`/`zh`/`mul`, русского нет;
`mul` требует espeak-ng. На Windows с русскими песнями это худший риск при лучшем
заявленном качестве. Оставляем как возможный будущий второй движок.

### C. Только Whisper, без базы текстов — отклонён

Всегда работает без LRCLIB, но текст распознаётся с ошибками (имена, припевы, пунктуация).
Для караоке это заметный дефект. Может стать отдельным флагом позже, не в MVP.

### D. Использовать готовый synced LRC из LRCLIB без выравнивания — только fallback

Быстро и часто точно, но тайминги привязаны к другой версии трека (длительность может
отличаться на десятки секунд). Основной путь — выравнивание по фактическому аудио;
готовый synced LRC используется как аварийный fallback, если autolrc не смог.

## 6. Архитектура и поток данных

```text
CLI (main.py)
  │
  ├─ downloader.py ──► source.mp3 + метаданные (название, артист, длительность, video_id)
  │
  ├─ lyrics_sync.py ─► reference lyrics.txt (LRCLIB / --lyrics)
  │                    + synced LRC (запасной вариант)
  │
  ├─ separator.py ───► vocals.wav + instrumental.wav (Demucs, two-stems)
  │
  ├─ lyrics_sync.py ─► lyrics.lrc (autolrc + Whisper, enhanced при успехе)
  │
  ├─ backgrounds.py ─► 3 фона по жанру (Unsplash или локальная генерация)
  │
  └─ video_builder.py ► output/<slug>_karaoke.mp4
```

Порядок важен: текст ищем до Demucs, чтобы не тратить минуты на разделение, если песни
нет в базе и пользователь не дал `--lyrics`.

## 7. Модули

```text
karaoke-mvp/
  main.py              # argparse, оркестрация, коды возврата
  config.py            # Settings, пути, env, жанровые стили, дефолты
  downloader.py        # yt-dlp: поиск, выбор результата, скачивание mp3 192k
  separator.py         # Demucs CLI, device/model, OOM-fallback
  lyrics_sync.py       # LRCLIB, выбор записи, язык, autolrc, парсер LRC
  backgrounds.py       # Unsplash API, локальные градиенты, credits
  video_builder.py     # MoviePy + PIL-рендер кадров, LRC-подсветка
  utils.py             # логирование, ffmpeg-shim, subprocess, slug, probe
  requirements.txt
  .env.example
  .gitignore
  README.md
  docs/superpowers/specs/2026-12-12-karaoke-mvp-design.md
  tests/
  cache/               # gitignored
  output/              # gitignored
```

Каждый модуль принимает явные пути/настройки и не читает глобальное состояние, кроме
`config.Settings`. Оркестрация — только в `main.py`.

## 8. Этапы

### 8.1 downloader.py

- Вход: `song`, опционально `artist`, `--audio` (локальный файл), `--cookies-from-browser`.
- Если `--audio`: проверить файл, длительность через `mutagen`, вернуть `Track` без сети.
- Иначе поиск `ytsearch10:<artist + song>` через `yt-dlp` Python API (`download=False`).
- Выбор результата:
  - отбросить длительность < 60 с или > 15 мин, live/playlist;
  - штрафовать заголовки с `cover`, `karaoke`, `instrumental`, `reaction`, `tutorial`,
    `slowed`, `8d`, `remix`;
  - поощрять uploader, оканчивающийся на `- Topic`, и заголовки `official audio`;
  - сходство названия через RapidFuzz + штраф за разницу длительности.
- Скачивание: `bestaudio/best`, postprocessor `FFmpegExtractAudio` → mp3 192 kbps,
  `noplaylist`, 3 ретрая, таймаут 30 с. Результат — `source.mp3`.
- Метаданные (`download_info.json`): video_id, webpage_url, title, artist/track/uploader,
  duration, thumbnail.
- Ошибки: `DownloadError` с подсказками (обновить yt-dlp, указать `--audio`, cookies).
- Отдельная функция `probe_duration(path)` через mutagen для локальных файлов.

### 8.2 lyrics_sync.py — артист, название, получение текста

Приоритет значений `title`/`artist` (одинаково для поиска, LRCLIB, титров и ключа кэша):

1. Явные `--artist` и `--song`.
2. Если в `--song` есть разделитель ` - `, ` – ` или ` — ` — разделить по первому вхождению
   на артиста и название. Дефисы без пробелов (`Jay-Z`) не трогать.
3. Для `--audio`: ID3/FLAC-теги через mutagen (`artist`, `title`), затем имя файла.
4. Для YouTube: `track`/`artist`/`creator` из метаданных, затем очищенный заголовок видео
   (убрать `(Official Video)`, `[HD]`, `Lyrics` и т.п.).

Если artist не определён — поиск LRCLIB идёт через `q`, титры показывают только название.
Найденные в LRCLIB `trackName`/`artistName` не перезаписывают явные значения, но
используются для отображения, если своих нет.

- Приоритет источников:
  1. `--lyrics file.txt` (или `.lrc`; из LRC извлекаются строки и сохраняется исходный
     synced LRC как fallback).
  2. LRCLIB `/api/search` по `track_name` + `artist_name` (если есть) или `q`.
  3. Если LRCLIB ничего не дал — понятная ошибка до Demucs: «текст не найден, передайте
     `--lyrics`». Whisper-транскрипция без опорного текста — не в MVP.
- Выбор записи LRCLIB:
  - отбросить `instrumental == true`;
  - сортировать по близости длительности к скачанному аудио, затем по RapidFuzz-сходству
    названия/артиста;
  - допуск ±10 с; если ближе ничего нет — взять лучшую и предупредить;
  - сохранить `lrclib_id`, название, артиста, длительность, `has_synced`.
- Референсный текст: `plainLyrics`; если пуст — строки из `syncedLyrics` без таймстампов;
  пустые строки удаляются, служебные `[Verse]`-метки autolrc отфильтрует сам.
- `syncedLyrics` сохраняется в `lyrics.synced.lrc` как fallback.
- User-Agent обязателен: `KaraokeMVP/0.1 (local app)`.

### 8.3 lyrics_sync.py — язык

- `--lang` — явный код Whisper (`ru`, `en`, …), высший приоритет.
- Если не задан: определить по письменности референсного текста:
  - кириллица → `ru`;
  - хангыль → `ko`; кана → `ja`; хань → `zh`;
  - латиница → `en`;
  - иначе → `en` с предупреждением.
- Не использовать автоопределение autolrc: ему нужен `ffprobe`, а мы не гарантируем его
  наличие. Явный код надёжнее и дешевле.

### 8.4 separator.py

- Команда: `python -m demucs --two-stems=vocals -n <model> -d <device> --out <cache>/demucs <source.mp3>`.
- Модель по умолчанию: `htdemucs_ft` на CUDA, `htdemucs` на CPU. Переопределяется
  `--demucs-model`.
- Выход Demucs: `<out>/<model>/<stem>/vocals.wav` и `no_vocals.wav`.
  Копируем/переименовываем в `vocals.wav` и `instrumental.wav` в папке песни.
- При `CUDA out of memory`: один автоматический ретрай с `--segment 7` и
  `PYTORCH_NO_CUDA_MEMORY_CACHING=1`; если снова OOM — CPU с предупреждением.
- Проверка: оба WAV существуют, длительность > 0, каналы/частота читаются.
- Первый запуск скачивает веса; в логе — куда и сколько примерно.

### 8.5 lyrics_sync.py — выравнивание

- Команда (через `sys.executable -m autolrc`, чтобы не зависеть от PATH):
  ```text
  python -m autolrc align
    --audio <cache>/vocals.wav
    --lyrics <cache>/lyrics.txt
    --output <cache>/lyrics.lrc
    --title <title> --artist <artist>
    --lang <lang>
    --model <small|medium|large-v3>
    --device <auto|cuda|cpu>
    --enhanced-lrc
    --json-report
  ```
- `cwd` — корень проекта, чтобы `.autolrc-cache` не расползался.
- Длительность: Whisper `small` по умолчанию (быстро, достаточно для строчной
  синхронизации); `--whisper-model medium` для качества. GPU — если доступна.
- После успеха:
  - проверить, что LRC содержит хотя бы одну строку с таймстампом;
  - прочитать `lyrics.json`: `average_confidence`, `resolved_line_count`,
    `unresolved_line_count`;
  - если `average_confidence < 0.5` — предупредить, но видео собрать;
  - если таймингов нет — считать стадию неуспешной.
- Fallback при ошибке autolrc: если есть `lyrics.synced.lrc` — использовать его,
  предупредить о возможном расхождении версий. Иначе — `AlignmentError` с подсказками
  (`--lang`, `--whisper-model medium`, `--lyrics`).
- При `CUDA out of memory` в stderr — один автоматический ретрай на CPU с той же моделью
  и предупреждением, что это может быть долго. Если и CPU-запуск не удался — ошибка
  с подсказкой `--device cpu --whisper-model small`.
- Выход: `lyrics.lrc` (enhanced или обычный), `lyrics.srt`, `lyrics.vtt`, `lyrics.json`.

**Контракт autolrc проверен по исходникам wheel 0.3.2:** CLI-команда и флаги совпадают,
`lyrics.srt`/`lyrics.vtt` пишет сам пакет, `lyrics.json` содержит `average_confidence`,
`resolved_line_count`, `unresolved_line_count`, `low_confidence`. `ffprobe` нужен только
для автоопределения языка; при явном `--lang` не вызывается. Enhanced LRC при неудачном
сопоставлении слов сам откатывается на строчный формат. Перед реализацией модулей
делаем проверочный прогон: `autolrc doctor` + выравнивание 10-секундного клипа.

### 8.6 backgrounds.py

- Жанр → 3 поисковых запроса и палитра. Полный маппинг:

| Жанр | Настроение | Примеры запросов Unsplash | Палитра |
|---|---|---|---|
| pop | ярко, тепло, позитив | colorful concert confetti, sunset bokeh, bright stage lights | коралл, золото, бирюза |
| dance | неон, вечеринка | neon party lights, club laser show, festival crowd night | фуксия, циан, фиолет |
| rock | тёмно, контрастно | dark concert stage smoke, electric guitar closeup, moody spotlight | алый, графит, янтарь |
| metal | индустриально, мрачно | industrial dark texture, fire sparks black, abandoned factory | багровый, сталь, чёрный |
| rap | город, ночь, неон | urban night neon city, graffiti wall dark, rain street lights | фиолет, лайм, синий |
| ballad | мягко, пастельно | soft pastel clouds, calm lake dawn, minimal soft light | лаванда, персик, дымка |
| chill | природа, покой | misty forest, ocean horizon minimal, cozy window rain | шалфей, крем, голубой |

- Unsplash: `GET /photos/random?query=...&orientation=landscape&count=3&content_filter=high`,
  заголовок `Authorization: Client-ID <UNSPLASH_ACCESS_KEY>`; скачать `urls.full` или
  `urls.regular`, проверить Pillow, обрезать/масштабировать под 1920×1080, сохранить JPEG.
- Ключ из `UNSPLASH_ACCESS_KEY` / `.env` / `--unsplash-key` (последний — с предупреждением,
  что ключ виден в списке процессов).
- Credits: `user.name`, `links.html` → `credits.json`; в видео — мелкая подпись текущего
  фото. Это требование Unsplash API guidelines.
- Если ключа нет, 403/429, сеть недоступна или фото битые — локальная генерация:
  градиенты палитры + мягкие световые пятна + шум + виньетка, 3 варианта, seed от song id.
- Фоны кэшируются глобально по жанру: `cache/backgrounds/<genre>/`. `--force-stage backgrounds`
  обновляет.

### 8.7 video_builder.py

- Вход: `instrumental.wav`, разобранный LRC, 3 фона + credits, title/artist/genre.
- Рендер: MoviePy `VideoClip` с функцией кадра на Pillow; `AudioFileClip` — инструментал.
  Это даёт полный контроль над текстом и не требует ImageMagick.
- Кадр 1920×1080, 30 fps:
  - фон: три изображения, смена каждые `duration/3`, кроссфейд 1.5 с, медленный
    Ken Burns (zoom 1.00→1.06, лёгкий дрейф);
  - затемняющий градиент: сверху под заголовок, в центре под текст;
  - заголовок и артист сверху; жанровый акцентный цвет;
  - текст: предыдущая строка (тускло), текущая (ярко), следующая (полутускло);
  - enhanced LRC: слова текущей строки окрашиваются по мере пения;
  - обычный LRC: текущая строка целиком + тонкий прогресс-подчёркивание;
  - прогресс-бар песни внизу; подпись фото справа внизу.
- Шрифт: автоопределение `segoeuib.ttf` / `arialbd.ttf` из `C:\Windows\Fonts`;
  fallback — DejaVuSans из Pillow/системы. Кириллица обязательна.
- Кодирование: `libx264`, `aac`, `yuv420p`, `+faststart`, CRF 20, preset medium.
  `--resolution 720p` — для скорости. Временный `.part.mp4`, затем атомарное переименование.
- Прогресс рендера — в консоль (proglog/tqdm), не молчать 10 минут.
- Проверка результата: файл существует, размер > 1 МБ, длительность близка к аудио.
- Если текст пуст/нет валидных таймингов — `RenderError` до запуска кодирования.

### 8.8 Парсер LRC

Поддерживаются оба формата autolrc:

```text
[00:45.50] Тёплое место, но улицы ждут отпечатков наших ног
[00:45.50]<00:45.50>Тёплое <00:46.10>место, <00:46.70>но <00:47.00>улицы...
```

Модель: `LyricsLine(start, end, text, words[])`, `WordTiming(start, text)`.
Конец строки — начало следующей; конец последнего слова — начало следующей строки
или `audio_duration`. Строки без таймингов пропускаются. Парсер покрыт unit-тестами.

## 9. Кэш и идемпотентность

```text
cache/
  <slug>__<hash8>/
    meta.json             # schema, query, artist, title, duration, genre, lang, keys
    source.<ext>          # mp3 после YouTube или исходный локальный файл
    download_info.json
    lyrics.txt            # референс
    lyrics_source.json    # LRCLIB id / user file / metadata
    lyrics.synced.lrc     # fallback, если был
    lyrics.lrc
    lyrics.srt
    lyrics.vtt
    lyrics.json           # отчёт autolrc
    vocals.wav
    instrumental.wav
    demucs/               # сырой выход Demucs
    render.json           # render_key + путь к готовому MP4
  backgrounds/
    pop/...
    rock/...
```

- Ключ папки: slug песни + `sha1(normalized song|artist)[:8]`.
- `meta.json` хранит вычисленные ключи стадий:
  - `align_key = sha256(autolrc_version | lang | whisper_model | device | enhanced |
    содержимое lyrics.txt | содержимое vocals.wav)[:16]`;
  - `render_key = sha256(renderer_version | genre | resolution | fps | содержимое lyrics.lrc |
    содержимое instrumental.wav | хэши файлов фонов | title | artist)[:16]`;
  - `source_hash` и `local_audio_hash` для локального `--audio`.
- Проверки повторного запуска:
  - `source.<ext>` валиден (mutagen: длительность > 0) → не скачивать;
  - `vocals.wav` + `instrumental.wav` валидны → не разделять;
  - `lyrics.txt` есть → не ходить в LRCLIB;
  - `lyrics.lrc` парсится и `align_key` совпадает → не запускать autolrc;
  - фоны жанра есть → не ходить в Unsplash;
  - `render.json.key == render_key` и файл по сохранённому пути существует →
    сообщить и выйти (если не `--force`).
- `--audio` — источник истины. Если хэш локального файла отличается от `local_audio_hash`,
  файл копируется в кэш, каскадно сбрасываются separation/alignment/render; текст
  перезапрашивается только если изменились title/artist/длительность.
- Каскад `--force-stage` (сбрасывает саму стадию и всё, что от неё зависит):

| Стадия | Что удаляется | Что пересчитывается |
|---|---|---|
| `download` | source, stems, lyrics, render | всё, кроме глобальных фонов |
| `separate` | stems, lyrics.lrc/json, render | разделение → выравнивание → рендер |
| `lyrics` | lyrics.*, render | LRCLIB → выравнивание → рендер |
| `backgrounds` | глобальные фоны жанра | фоны; старые render_key перестают совпадать, видео перерендерится |
| `render` | render.json (файл не трогаем до записи) | только рендер |

- `--force` — удалить папку песни и пересобрать всё; глобальные фоны **не** трогает.
- `meta.json` несовместимой схемы → пересоздать папку с предупреждением.
- В логах явно писать `[кэш] использую ...` / `[кэш] пересчитываю ...`.

### 9.1 Выходной файл

- По умолчанию: `output/<slug>_karaoke.mp4`.
- Если файл существует и его `render_key` совпадает — пропуск.
- Если файл существует с другим ключом (другой жанр/разрешение/текст) — не перезаписывать
  молча: писать `output/<slug>_<genre>_karaoke.mp4`, при коллизии — с `_<resolution>`,
  затем с числовым суффиксом. Выбранный путь логируется.
- `--output PATH` — явный файл, перезаписывается (ответственность пользователя).
- `render.json` хранит путь к готовому MP4. Если файл удалён или `--output-dir` изменён —
  рендер выполняется заново (исходники и тайминги остаются в кэше).
- Временная запись — `<output>.part.mp4`, затем атомарное переименование.

## 10. Ошибки, логирование, коды возврата

- Базовый `KaraokeError(stage, message, hint)` и подклассы: `DownloadError`,
  `SeparationError`, `LyricsNotFoundError`, `AlignmentError`, `BackgroundError`, `RenderError`.
- `main` ловит, печатает:
  ```text
  ОШИБКА [выравнивание]: autolrc завершился с кодом 1
  Подсказка: укажите --whisper-model medium или --lyrics путь/к/тексту.txt
  ```
  и возвращает 1. `KeyboardInterrupt` → 130. Ошибка аргументов → 2 (argparse).
- Логи: `logging`, формат `HH:MM:SS | LEVEL | сообщение`, этапы `[1/6] ... [6/6]`.
  `--verbose` включает debug и потоковый вывод subprocess. Секреты не логируются.
- Стартовая проверка окружения: Python, ffmpeg (система или shim), torch, demucs,
  autolrc, шрифт. Каждая ошибка — с командой установки.
- ffmpeg: если нет в PATH, `utils.ensure_ffmpeg()` берёт бинарник из `imageio-ffmpeg`,
  копирует в `<project>/.bin/ffmpeg.exe` и добавляет `.bin` в PATH для дочерних процессов.
  `ffprobe` не требуется: язык задаём явно.
- Demucs/autolrc запускаются subprocess'ами; на ошибке в лог попадают последние 30 строк
  stderr, полный вывод — в `--verbose`.

## 11. CLI

```text
python main.py --song "Название" [опции]
```

| Опция | По умолчанию | Смысл |
|---|---|---|
| `--song` | обязателен | Название или «Артист - Название» |
| `--artist` | из строки/метаданных | Уточняет поиск и LRCLIB |
| `--genre` | `pop` | `pop,dance,rock,metal,rap,ballad,chill` |
| `--lang` | авто по письменности | `ru`, `en`, … |
| `--lyrics` | — | Свой txt/lrc вместо LRCLIB |
| `--audio` | — | Локальный mp3/wav/flac вместо YouTube |
| `--output-dir` | `output` | Куда класть MP4 |
| `--output` | — | Явный путь к файлу (перезаписывает) |
| `--resolution` | `1080p` | `1080p` или `720p` |
| `--whisper-model` | `small` | `base/small/medium/large-v3` |
| `--demucs-model` | auto | `htdemucs_ft` / `htdemucs` |
| `--device` | `auto` | `auto/cuda/cpu` |
| `--unsplash-key` | env | Ключ Unsplash |
| `--cookies-from-browser` | — | Для yt-dlp |
| `--force` | выкл | Пересобрать всё |
| `--force-stage` | — | `download/separate/lyrics/backgrounds/render` |
| `--verbose` | выкл | Подробный лог |
| `--version` | — | Версия |

Жанр не определяется автоматически: YouTube почти не отдаёт надёжный жанр, а селект —
это одна строка CLI. Это осознанное решение, не баг.

## 12. Зависимости и установка

`requirements.txt` (torch ставится отдельно с нужным индексом):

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
pytest>=8          # dev
```

`yt-dlp[default]` включает `yt-dlp-ejs` и вспомогательные зависимости; на машине уже есть
Node.js 24, который yt-dlp может использовать как JS-runtime для YouTube. Если Node нет,
README предлагает `winget install DenoLand.Deno` или `pip install "yt-dlp[deno]"`.

Важно: `autolrc-tools` не тянет `stable-ts`, `rapidfuzz` и `tqdm` в базовых зависимостях,
хотя импортирует их. Поэтому они перечислены явно. `audio-separator` не нужен — вокал
отделяет Demucs, а autolrc получает уже готовый `vocals.wav`.

Установка Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
# CUDA-сборка; если GTX 1070 не поддержит — поставить CPU-сборку
pip install torch --index-url https://download.pytorch.org/whl/cu126
pip install -r requirements.txt
# ffmpeg: либо winget install Gyan.FFmpeg, либо автоматический shim из imageio-ffmpeg
```

README описывает оба пути для torch, проверку `python -c "import torch; print(torch.cuda.is_available())"`,
установку ffmpeg, первый запуск (скачивание весов), типичные ошибки и лицензионную оговорку.

## 13. Тестирование и приёмка

Unit-тесты (без сети/моделей):

- парсер LRC: обычный, enhanced, пустые строки, битые таймстампы;
- выбор записи LRCLIB по длительности (больше/меньше допуска);
- определение языка по письменности;
- маппинг жанров и палитр;
- slug и ключ кэша;
- инвалидация `align_key` при смене vocals/текста и каскад `--force-stage`;
- выбор свободного имени выходного файла при коллизии жанров;
- сборка команды Demucs/autolrc (без запуска);
- ffmpeg-shim при отсутствии системного ffmpeg (мок).

Контрактный тест autolrc (перед реализацией модулей, после установки зависимостей):
`autolrc doctor` и выравнивание 10-секундного клипа с явным `--lang ru`; проверить
наличие `lyrics.lrc`, `lyrics.json`, поля `average_confidence`, `lyrics.srt`/`.vtt`.

Smoke-тест рендера:

- сгенерировать 6-секундный WAV, фиктивный enhanced LRC и локальные фоны;
- собрать видео 720p/30fps через `video_builder.build()`;
- проверить, что файл существует, читается, длительность ≈ 6 с.

Ручная приёмка:

1. `python main.py --song "Кино - Группа крови" --genre rock --lang ru` → MP4.
2. Повторный запуск → все стадии из кэша, кроме ничего.
3. Песня без текста в LRCLIB → ошибка до Demucs с подсказкой `--lyrics`.
4. Без Unsplash-ключа → видео собирается на локальных фонах.
5. `--force-stage separate` → пересчитывается только разделение.

Критерий готовности MVP: пункты 1–4 проходят на машине пользователя; unit-тесты зелёные;
README позволяет поставить проект с нуля.

## 14. Риски и меры

| Риск | Мера |
|---|---|
| YouTube блокирует/меняет API | обновление yt-dlp, `--cookies-from-browser`, `--audio` |
| CUDA OOM на GTX 1070 | `--segment 7`, отключение кэша CUDA, авто-fallback на CPU |
| Нет текста в LRCLIB | ошибка до Demucs + `--lyrics`; synced LRC как fallback |
| autolrc/Whisper падает | fallback на synced LRC; понятная ошибка с моделью/языком |
| Нет ключа/лимит Unsplash | локальные градиентные фоны |
| Долгий рендер 1080p | `--resolution 720p`, CRF/preset, кэш фонов |
| Первый запуск качает гигабайты | явное сообщение о загрузке весов и месте кэша |
| Авторские права | README: только контент, на который есть права |

## 15. Что оставляем билдеру

- Точную структуру dataclass'ов и сигнатуры функций.
- Конкретную реализацию Ken Burns/кроссфейда и раскладку текста (в рамках описания).
- Подбор шрифта и точные размеры/отступы.
- Реализацию локальных фонов (конкретные градиенты/шум).
- Выбор CPU/GPU-сборки torch, которая реально работает на GTX 1070.
- Формулировки сообщений и тексты README (по-русски, понятно).
- Тестовые фикстуры и моки.

## 16. Открытые вопросы

Нет. Всё, что влияет на состав MVP, решено выше. Если при реализации выяснится, что
конкретная CUDA-сборка torch не поддерживает GTX 1070, используется CPU-режим без
изменения дизайна.
