# Karaoke MVP

Настольное приложение (и CLI): название песни → караоке-MP4 с инструменталом, синхронизированным текстом и жанровым фоном.

## Приложение (двойной клик)

Дважды кликните по **`Караоке.exe`** в папке проекта — откроется окно с тёмным дизайном
(консоль не появляется). В окне:

- **Песня** — название, можно «Исполнитель - Название»;
- **Язык** — авто / `ru` / `en`; **Качество** — 720p (быстрее) или 1080p (лучше);
- **Свои материалы** (раскрывающийся блок) — свой текст `.txt`/`.lrc` и своё аудио
  `.mp3`/`.wav`/`.flac`/`.m4a`;
- **Создать караоке** — запуск; справа — светящийся шар-индикатор: кольцо вокруг него
  показывает прогресс, цвет — состояние (ожидание → работа → готово зелёным → ошибка
  красным), под шаром — текущий этап и статус, ниже — шесть этапов (аудио → текст →
  вокал → тайминги → фон → видео) и лог;
- по завершении — путь к MP4 и кнопки **«Открыть видео»** / **«Показать в папке»**.
- Жанр фона в приложении — `pop` по умолчанию; другой жанр можно задать в CLI
  (`--genre rock` и т.п.).

![Окно приложения](docs/app-preview.png)

Первый запуск новой песни занимает несколько минут (1080p-рендер полной песни на CPU —
около 25 минут, 720p быстрее); повторный запуск берёт готовое из кэша. Приложение
работает под `pythonw.exe`, поэтому окно консоли не открывается. Если `.venv` ещё не
создан, `Караоке.exe` покажет подсказку с командами установки.

Консольные варианты остаются: `Караоке.cmd` (меню в консоли) и `python main.py ...` (CLI).

## Возможности

- **Поиск и скачивание с YouTube** через `yt-dlp` (или свой локальный аудиофайл `--audio`).
- **Текст песни**: база [LRCLIB](https://lrclib.net) или свой файл `--lyrics` (`txt` / `lrc`).
- **Отделение вокала** моделью Demucs (`htdemucs_ft` на GPU, `htdemucs` на CPU): инструментал без вокала.
- **Синхронизация текста** через `autolrc` (Whisper) с пословной подсветкой (enhanced LRC), а также `.srt`/`.vtt`.
- **Жанровые фоны**: фото с Unsplash при наличии ключа или локальные градиенты без него; палитра и акцент под жанр.
- **Кэш** всех дорогих стадий: повторный запуск не скачивает, не разделяет и не выравнивает заново.
- **1080p** (1920×1080) или **720p** (1280×720) MP4 (H.264/AAC).

## Требования

- Windows 10/11 (PowerShell).
- Python 3.11–3.12 (проверено на 3.12.10).
- `ffmpeg` (см. ниже — можно ничего не устанавливать вручную).
- Около 5 ГБ на веса моделей и зависимости (плюс место под кэш и готовые видео).
- GPU NVIDIA с CUDA — опционально; без неё всё работает на CPU, но медленнее.
- Deno — опционально для `yt-dlp` на YouTube: `yt-dlp` может предупредить
  `No supported JavaScript runtime could be found` (по умолчанию включён только Deno).
  Скачивание при этом обычно работает; убрать предупреждение можно командой
  `winget install DenoLand.Deno` или `pip install "yt-dlp[deno]"`.

## Установка

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu124
pip install -r requirements.txt
```

Если запуск на PowerShell запрещает скрипты активации, выполните
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` или запускайте команды через
`.\.venv\Scripts\python.exe` (например, `.\.venv\Scripts\python.exe main.py ...`).

**CPU-вариант PyTorch** (если нет NVIDIA GPU или CUDA-сборка не подходит):

```powershell
pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cpu
```

Проверка, что PyTorch видит GPU (должно вывести `True`; `False` — будет использован CPU):

```powershell
python -c "import torch; print(torch.cuda.is_available())"
```

## ffmpeg

Вариант 1 — установить системный:

```powershell
winget install Gyan.FFmpeg
```

Вариант 2 — **ничего не делать**: пакет `imageio-ffmpeg` из `requirements.txt` автоматически
подставит бинарник в `.bin/ffmpeg.exe` при первом запуске. `ffprobe` не требуется.

## Unsplash (опционально)

Скопируйте `.env.example` в `.env` и впишите ключ `UNSPLASH_ACCESS_KEY`
(получить: <https://unsplash.com/developers>):

```powershell
Copy-Item .env.example .env
```

Без ключа используются локальные градиентные фоны в палитре жанра — всё работает без Unsplash.
Ключ также можно передать флагом `--unsplash-key` (но он будет виден в списке процессов).

## Быстрый старт

```powershell
python main.py --song "Кино - Группа крови" --genre rock --lang ru
```

Результат: `output/kino-gruppa-krovi_karaoke.mp4`.

## Запуск двойным кликом

Дважды кликните по `Караоке.cmd` в папке проекта — откроется окно с вопросами:

1. Название песни (можно «Исполнитель - Название»).
2. Жанр (номер или название, по умолчанию `pop`).
3. Язык текста: `ru`, `en` или Enter — определить автоматически.
4. Качество: `1` — 720p (быстрее), `2` — 1080p (качественнее).
5. Свой текст `.txt`/`.lrc` и своё аудио `.mp3/.wav/.flac/.m4a` — можно оставить пустыми.

После обработки окно покажет путь к готовому MP4 и предложит открыть видео; окно не закроется
до нажатия клавиши. Те же аргументы, что и у `main.py`, можно передать сразу:
`Караоке.cmd --song "Кино - Группа крови" --genre rock --lang ru` (меню тогда не появится).

## Примеры

```powershell
# Свой текст песни (txt или lrc)
python main.py --song "Кино - Группа крови" --genre rock --lang ru --lyrics my.txt

# Локальное аудио вместо YouTube
python main.py --song "Кино - Группа крови" --genre rock --lang ru --audio track.mp3

# Быстрый рендер 720p
python main.py --song "Кино - Группа крови" --genre rock --lang ru --resolution 720p

# Повторно отделить вокал (и пересчитать зависящие от него тайминги и рендер)
python main.py --song "Кино - Группа крови" --genre rock --lang ru --force-stage separate

# Пересобрать всё для этой песни (глобальные фоны не трогаются)
python main.py --song "Кино - Группа крови" --genre rock --lang ru --force
```

Для `--audio` название и исполнитель для поиска текста в LRCLIB и титров берутся в первую
очередь из `--song`/`--artist` (строка `--song` вида «Артист - Название» разделяется на
исполнителя и название); теги файла и имя файла используются только как запасной вариант
для недостающих значений. Поэтому в примере выше `--song "Кино - Группа крови"` задаёт
исполнителя «Кино» и название «Группа крови» независимо от имени `track.mp3`.

## Опции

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
| `--force-stage` | — | `download/lyrics/separate/align/backgrounds/render` |
| `--verbose` | выкл | Подробный лог |
| `--version` | — | Версия |

Жанр не определяется автоматически: YouTube почти не отдаёт надёжный жанр, а выбор жанра —
это одна строка CLI.

## Как это работает

Пайплайн состоит из шести стадий:

```text
[1/6] скачивание  downloader.py   → source.mp3 + download_info.json (или --audio)
[2/6] текст       lyrics_sync.py  → lyrics.txt, lyrics.synced.lrc (LRCLIB / --lyrics)
[3/6] разделение  separator.py    → vocals.wav + instrumental.wav (Demucs, two-stems)
[4/6] выравнивание lyrics_sync.py → lyrics.lrc (enhanced), .srt, .vtt, .json (autolrc + Whisper)
[5/6] фоны        backgrounds.py  → 3 фона по жанру (Unsplash или локальные градиенты)
[6/6] рендер      video_builder.py → output/<slug>_karaoke.mp4
```

Текст ищется **до** Demucs: если песни нет в LRCLIB и не передан `--lyrics`, запуск
завершается с понятной ошибкой, не тратя минуты на разделение.

Кэш песни: `cache/<slug>__<hash8>/` (папка выбирается по CLI-парам `--song`/`--artist`:
slug — «артист-название», hash8 — от нормализованных названия и исполнителя; slug готового
MP4 в `output/` строится уже от итоговых title/artist трека):

```text
cache/
  <slug>__<hash8>/
    meta.json             # query, artist, title, duration, genre, lang, ключи стадий
    source.<ext>          # mp3 после YouTube или исходный локальный файл
    download_info.json
    lyrics.txt            # референсный текст
    lyrics_source.json    # LRCLIB id / пользовательский файл
    lyrics.synced.lrc     # synced LRC из LRCLIB (запасной вариант)
    lyrics.lrc            # итоговые тайминги (enhanced LRC)
    lyrics.srt
    lyrics.vtt
    lyrics.json           # отчёт autolrc (average_confidence и др.)
    vocals.wav
    instrumental.wav
    demucs/               # сырой выход Demucs
    render.json           # ключ рендера и путь к готовому MP4
  backgrounds/
    pop/  dance/  rock/  metal/  rap/  ballad/  chill/
      bg1.jpg bg2.jpg bg3.jpg credits.json
```

Глобальные фоны по жанру лежат в `cache/backgrounds/<genre>/` и общие для всех песен.
Повторный запуск с теми же параметрами использует кэш (в логе — `[кэш] использую ...`) и
сообщает путь к готовому видео, не запуская Demucs, Whisper и рендер. Если видео должно
получиться с другими параметрами (жанр, разрешение, текст), существующий файл не
перезаписывается молча: выбирается свободное имя `output/<slug>_<genre>_karaoke.mp4` и т.д.
Сбросить одну стадию (и всё, что от неё зависит) можно через `--force-stage`.

## Первый запуск

При первом запуске Demucs и Whisper скачают веса моделей (сотни МБ–ГБ) в `~/.cache/torch`
(Demucs) и `~/.cache/whisper` (Whisper), плюс может понадобиться сеть для самого YouTube и
LRCLIB. Это долго: первый прогон обычно занимает 20–40 минут (1080p-рендер на CPU может
занять ~25 минут) в зависимости от GPU и скорости интернета.

## Типичные ошибки и решения

| Симптом | Что делать |
|---|---|
| `yt-dlp` не качает | обновить yt-dlp, `--cookies-from-browser chrome`, `--audio` |
| «текст не найден» | указать `--lyrics файл.txt` или `--lang` |
| CUDA out of memory | автоматический fallback уже есть; ускорить: `--device cpu --whisper-model small` |
| Нет ffmpeg | `winget install Gyan.FFmpeg` или переустановить `imageio-ffmpeg` |
| Очень долгий рендер | `--resolution 720p` |
| Нет фонов Unsplash | проверить ключ/лимит; без ключа локальные фоны работают всегда |

## Тесты

```powershell
# Быстрые unit-тесты (без сети и моделей)
python -m pytest -q -m "not slow and not network"

# Smoke-рендер видео (медленный, ~25 с)
python -m pytest tests/test_video_build.py -q -m slow
```

## Права

Инструмент предназначен только для контента, на который у пользователя есть права.
Скачивание с YouTube и использование текстов песен — ответственность пользователя.

## Ограничения MVP

- Нет GUI и пакетной обработки.
- Нет смены тональности/темпа и вертикального видео.
- Жанр не определяется автоматически — его выбирает пользователь.
- Качество разделения зависит от Demucs: это не студийный мастер, а лучшее доступное
  разделение вокала и инструментала.
- Текст без опорного источника (только Whisper-транскрипция) не поддерживается: нужен
  LRCLIB или `--lyrics`.
