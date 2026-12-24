# FrameForge

Локальное приложение: сценарий → анализ (DeepSeek API) → раскадровка → кадры через Google Flow (мост: инструмент во Flow + Tampermonkey) → проверки, озвучка, монтаж, экспорт. Код — пакет `imagegen/`, сервер `http://127.0.0.1:8765`.

## Команды

- Запуск: `.\Start.cmd` (ключ в `DEEPSEEK_API_KEY`).
- Тесты Python: `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"` (около 8 минут; для правки запускай один модуль: `-m unittest tests.test_имя`).
- Тесты моста: `node --test tests/flow_bridge.spec.mjs tests/flow_controls.spec.mjs tests/flow_v1.spec.mjs`.
- Git не в PATH: `C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\git\cmd\git.exe -c safe.directory=D:/FrameForge`.

## Правила

- Единственный исходник userscript: `imagegen/static/frameforge-flow-v1.user.js`. После правки повысь версию в заголовке.
- Секреты: `settings.json`, `.env`, `data/` не читать и не печатать. Ключи в отчёты и коммиты не попадают.
- Правки делай общими (через класс сцены, инвариант, проверку), а не под ID проекта или номер кадра.
- Перед правкой реальной базы `data/app.sqlite` делай копию.
- После правок Python пользователь перезапускает сервер.
- Не запускай `git reset`, `git checkout .`, массовую очистку.

## Где что

- `imagegen/service.py` — основная логика (большой файл, читай по частям через Grep).
- `imagegen/script_analysis/`, `imagegen/analyzer_v3/` — анализатор.
- `imagegen/forgotten_cities/` — профиль канала «Забытые города».
- `integrations/flow-v1/` — исходники инструмента Flow и документация моста.
- Старые отчёты: `docs/archive/` (устарели, не читать без причины).

## Известное

- Красных тестов нет (24.12.2026); как запускать интерфейсные — `docs/TEST_BASELINE.md`.
- Старые бэкенды (Groq, ComfyUI, локальная Qwen) остались в коде как наследие; рабочий стек — DeepSeek + Flow.
