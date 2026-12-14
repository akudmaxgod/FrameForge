# Задача: закоммитить накопленную работу и подготовить к выкладке на GitHub

Git не в PATH: `C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\git\cmd\git.exe -c safe.directory=D:/FrameForge`.

## Что уже проверено

- В изменениях (около 40 файлов + новые) строк, похожих на API-ключи, не найдено (поиск по `sk-…`, `gsk_…`, `AIza…`, `ghp_…`, `Bearer …`).
- Удалённый репозиторий: `origin = https://github.com/akudmaxgod/FrameForge.git`.
- **Ветки разошлись:** локальная `master` на 111 коммитов впереди `origin/main`, а в `origin/main` есть 8 коммитов (последний `c490387`, 2026-11-19), которых нет в `master`. Обычный `push master:main` не пройдёт. Ничего не перезаписывать силой.

## Что сделать

1. **Не коммитить** (добавить в `.gitignore`):
   - `settings.json.bak-keys` — копия настроек с ключами. Шаблон `settings.json.*`.
   - `docs/baseline/.stage8-tmp/` — временные файлы тестов (картинки, метаданные).
   - `docs/baseline/c_drive_scan.txt` — скан диска C:, личные пути.
2. Перед коммитом ещё раз проверить, что в индекс не попали `settings.json`, `.env`, `data/`, `*.sqlite`, файлы с ключами. Сами эти файлы не открывать и не печатать.
3. Разложить работу на коммиты по задачам (примерно):
   - реальные люди: `imagegen/real_people.py`, анализатор (`script_analysis/*`), `subject_policy.py`, `domain.py`, `service.py`, `worker.py`, `server.py`, кнопки в `app.js`/`index.html`, `tests/test_real_people.py`;
   - стиль «Советская плёнка» для кадров: `visual_style.py`, `generation_scene.py`, `ui-config.mjs`, `presets/soviet-film.png`, `tests/test_film_style.py`;
   - ИИ-сток / поиск материалов: `material_search/*`, `material-search.*`, `tests/test_ai_stock.py`, `pixabay-scenario-ui.test.mjs`;
   - подписи и шрифты: `montage_title*.py`, `montage-titles.mjs`, `static/fonts/*` (с OFL-лицензиями), тесты подписей;
   - эффекты и экспорт: `montage_effects.py`, `montage-effect-shader.mjs`, `montage-effects.mjs`, `gpu_pixels.py`, `finished_video_gpu.py`, `export_*.py`, `editing.py`, `montage-*.mjs`, `montage.css`, тесты монтажа/экспорта;
   - документы: `docs/CODEX_TASK_*.md`, `docs/baseline/*.txt`.
   Если файл относится к нескольким задачам (например `service.py`, `app.js`), можно объединить в один коммит — главное, чтобы ничего не потерялось.
   Сообщения коммитов — по-английски, в стиле прежних (`git log`).
4. Предложить пользователю способ выложить, не теряя 8 коммитов из `origin/main`:
   выяснить, что в них; либо слить `origin/main` в `master` (merge, без rebase и без `--force`), либо выложить `master` в отдельную ветку на GitHub. Решение и сам `push` — за пользователем.
5. После коммитов прогнать тесты монтажа и реальных людей:
   `.\.venv\Scripts\python.exe -m unittest tests.test_montage tests.test_montage_effects tests.test_real_people tests.test_export_fast`.

## Нельзя

- `git reset`, `git checkout .`, `push --force`, удаление файлов.
- Читать или печатать `settings.json`, `.env`, `data/`, `settings.json.bak-keys`.
