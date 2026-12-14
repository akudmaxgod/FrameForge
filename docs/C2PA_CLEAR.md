# c2pa_clear — передача в основной проект

Модуль очищает MP4 от C2PA и меток кодировщика. Написан с нуля по результатам анализа
приложения «Denzl clear C2PA Beta 1.0» (его код НЕ копировался; повторён только подход).

## Файлы
- `c2pa_clear.py` — один файл, только stdlib + ffmpeg/ffprobe. Python 3.9+.
- `test_c2pa_clear.py` — 5 тестов (`python test_c2pa_clear.py`, нужен ffmpeg).

## API
```python
from c2pa_clear import clean_file, scan, probe, verify, unique_output, CleanError, CancelledError

res = clean_file(
    "in.mp4",                       # dst по умолчанию: unique_output(src) -> in_clear.mp4 / in_clear_2.mp4
    progress=lambda frac, eta: ..., # frac 0..1, eta сек или None
    status=lambda s: ...,           # "scan" | "remux" | "rebuild" | "verify"
    should_cancel=lambda: flag.is_set(),
    force=False,                    # True = обрабатывать даже без найденных меток
    neutral_handlers=False,         # True = ДОП. сверх оригинала: пустые имена hdlr (VideoHandler/SoundHandler),
                                    #          ftyp = mp42/isom (убирает бренды isom/iso2/avc1/mp41)
)
# CleanResult: skipped, output, size, info{duration,width,height,vcodec,acodec,abitrate,size},
#              scan_before, scan_after, verify_ok, notes
```
- Блокирующая функция: в GUI запускать в потоке/воркере, колбэки вызываются из этого потока
  (в Tkinter — через `queue` + `after`, как делал оригинал).
- Ошибка/отмена -> выходной файл удаляется, временная папка чистится.
- `CleanError` (общая), `CancelledError` (подкласс).
- CLI: `python c2pa_clear.py a.mp4 b.mp4 [--force] [--neutral] [-o out.mp4]`; код возврата 0/1/2.

## ffmpeg
Ищется по порядку: `$C2PA_CLEAR_FFMPEG_DIR`, `sys._MEIPASS`, папка модуля, папка `argv[0]`, PATH.
Для PyInstaller/Nuitka положите `ffmpeg.exe` и `ffprobe.exe` рядом. Если ffprobe нет,
`probe` откатывается на разбор вывода `ffmpeg -i`. Лицензию бинарников ffmpeg (LGPL/GPL)
учитывайте при поставке.

## Что делает (по шагам)
1. `scan` — сигнатуры `c2pa C2PA jumb Lavc Lavf x264 udta ilst`. Нет ни одной -> `skipped=True`.
2. `remux` — ffmpeg: `-map 0:v? -map 0:a? -map_metadata -1 -c:v copy -bsf:v filter_units=remove_types=6
   -c:a aac -b:a <битрейт исходника, 96..256, по умолчанию 224>k -metadata:s:*:language=und
   -movflags +disable_chpl`. Запасной энкодер `aac_mf`. Видео не перекодируется.
3. `rebuild_container` — убирает `udta meta ilst free skip wide uuid` (в т.ч. внутри moov), обнуляет
   creation/modification time (mvhd/tkhd/mdhd), язык mdhd = `und`, пересчитывает `stco/co64`.
4. `_blank_strings` — нули вместо `Lavc`, `Lavf`, `x264 - core` в готовом файле.
5. `verify` — `ftyp` в начале, длительность ±1 с, декодирование первых и последних 2 с без ошибок,
   нет остаточных `c2pa/C2PA/Lavc/Lavf/x264`.

## Отличия от оригинала (намеренные)
- Смещения чанков считаются от реальной новой раскладки (оригинал учитывал только удалённые
  боксы и рассчитывал на moov в конце). Работает и для moov в начале (faststart) — проверено.
- Нет 8 лишних нулевых байт после 64-битного заголовка бокса (баг оригинала).
- После `aac_mf` тоже затираются строки (в оригинале — нет).
- Остаточные метки проверяются в `verify`.

## Проверено
6 тестов проходят (в т.ч. `neutral_handlers` для moov в конце и в начале); результат по умолчанию побайтно совпадает с восстановленным ядром оригинала на 5 тестовых файлах: moov в конце, moov в начале, пропуск уже чистого файла, защита от
dst == src, отмена удаляет выход. Тестовые файлы — синтетические (ffmpeg testsrc, H.264+AAC,
поддельный верхнеуровневый `uuid`-бокс с текстом `jumb c2pa`).

## НЕ проверено / ограничения (важно)
- Реальные C2PA-файлы (Sora, Runway, Adobe, камеры с Content Credentials) не тестировались.
  C2PA в MP4 обычно лежит в верхнеуровневом `uuid`-боксе — он удаляется, но стоит прогнать
  на реальных образцах и проверить `c2patool`/contentcredentials.org.
- Только MP4/MOV-контейнер с H.264+AAC как в оригинале. HEVC/AV1: SEI-фильтр `remove_types=6`
  специфичен для H.264, строки кодировщика в потоке могут остаться. WebM/MKV не поддерживаются.
- Аудио всегда перекодируется (AAC) — небольшая потеря качества, как в оригинале.
- Имена хендлеров (`hdlr` name, "VideoHandler"/"SoundHandler") и бренды ftyp по умолчанию не трогаются (как в оригинале); включаются флагом `neutral_handlers` / `--neutral`. Тип кодека `avc1` в `stsd` остаётся — он нужен плееру.
- GUI оригинала (Tkinter, drag&drop, очередь, лог, счётчик) не переносился — только ядро.
- Видео с «водяными знаками» внутри самих пикселей/аудио (SynthID и т.п.) это не убирает.

## Этическая заметка
Инструмент удаляет сведения о происхождении файла. Для приватности это нормально; для выдачи
ИИ-контента за обычную съёмку или обхода требований платформ маркировать ИИ-контент — нет.
Решите, нужен ли в вашем проекте предупреждающий текст/опция.
