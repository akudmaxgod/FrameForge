# FrameForge

## Установка с GitHub на Windows

1. Установите [Git для Windows](https://git-scm.com/download/win) для клонирования и последующих обновлений.
2. В PowerShell выполните `git clone https://github.com/akudmaxgod/FrameForge.git`, затем `cd FrameForge` и дважды щёлкните `Setup.cmd`.
3. Запустите `Start.cmd`. При первом запуске мастер помогает подключить DeepSeek и Flow. Для обновления откройте «Настройки → Обновления». Если приложение не запускается, закройте его и запустите `Update.cmd`.
4. В «Настройки → Мост Google Flow» откройте общий инструмент, добавьте его в свой аккаунт и откройте в своём проекте Flow.

Для выпуска из чистой ветки `master` используйте `.\Publish.ps1 -Version 0.3.0 -Notes "Что нового"`.
`-DryRun` создаёт локальный снимок и коммит версии без отправки. Для отправки проверенного снимка выполните `git push origin publish/main:main`.


Локальное веб-приложение, которое превращает сценарий в раскадровку и готовые кадры. Анализ сценария выполняет DeepSeek по API, картинки создаются в Google Flow через мост (инструмент внутри Flow и скрипт Tampermonkey), остальное — проекты, персонажи, локации, очередь, проверки, монтаж и экспорт — работает на этом компьютере.

Локальная Qwen используется для научпопа и анализа материалов для монтажа. Исторические отчёты хранятся в [docs/archive](docs/archive).

## Как это работает

```
сценарий → анализатор (DeepSeek API) → сцены, персонажи, локации, контракты кадров
        → промпты (FrameForge) → мост → Google Flow → готовые кадры → FrameForge
        → проверки, выбор, озвучка, монтаж, экспорт
```

- **Сервер:** Python, SQLite (WAL), страница `http://127.0.0.1:8765`. Код — пакет `imagegen/`.
- **Анализатор:** `imagegen/script_analysis/` и общие компоненты паспорта в `imagegen/shared_nlp/`. Ключ берётся из переменной окружения `DEEPSEEK_API_KEY` (или `.env`).
- **Мост с Google Flow:** userscript [imagegen/static/frameforge-flow-v1.user.js](imagegen/static/frameforge-flow-v1.user.js) (единственный исходник; сервер раздаёт его по `http://127.0.0.1:8765/frameforge-flow-v1.user.js`) и инструмент в Flow. Подробности и порядок обновления — в [integrations/flow-v1/README.md](integrations/flow-v1/README.md).
- **Режимы:** универсальная раскадровка под любую историю и научные объяснения (`science_*`). Пресет «Забытые города» скрыт в интерфейсе; его код (`imagegen/forgotten_cities/`) оставлен только для чтения старых проектов, см. [docs/LEGACY_BACKENDS.md](docs/LEGACY_BACKENDS.md).

## Запуск

```powershell
.\Start.cmd
```

Откроется `http://127.0.0.1:8765`. Данные и логи — в папке `data/` (в git не попадает). Ключ DeepSeek задайте до запуска:

```powershell
$env:DEEPSEEK_API_KEY = "ваш ключ"
```

## Тесты

```powershell
# Python
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"

# Мост Flow (Node.js)
node --test tests/flow_bridge.spec.mjs tests/flow_controls.spec.mjs tests/flow_v1.spec.mjs
```

Известные падения на момент уборки — в [docs/TEST_BASELINE.md](docs/TEST_BASELINE.md).

## Структура

| Путь | Назначение |
| --- | --- |
| `imagegen/` | сервер, анализатор, домен, очередь, проверки, монтаж |
| `integrations/flow-v1/` | исходники инструмента Flow и документация моста |
| `tests/` | тесты Python и Node.js |
| `scripts/` | вспомогательные и диагностические скрипты |
| `docs/` | актуальная документация, `docs/archive` — старые отчёты |
| `data/`, `models/`, `backends/`, `runtimes/`, `outputs/`, `work/`, `scratch/` | локальные данные и тяжёлые файлы, в git не входят |

## Секреты

Ключи API не хранятся в репозитории: `settings.json`, `.env` и `data/` находятся в `.gitignore`. Не печатайте и не копируйте содержимое этих файлов в отчёты и чаты.

Сторонние компоненты — в [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
