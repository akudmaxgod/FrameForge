# Базовый результат тестов (до уборки, 10.12.2026)

Команда: `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"`
Итог: **1033 теста, 17 failures, 71 errors, 2 skipped** (около 12 минут). Полный лог — `docs/baseline/before.txt`.

Из 88 проблемных тестов 41 — это модули тестов, которые **не загружаются вообще** (поэтому реальное число тестов больше 1033).

## 1. Тесты ссылаются на удалённый код (около 41 модуль)

Модули, которых нет в `imagegen/` и никогда не было в git (удалены при переходе на DeepSeek до первого коммита):

- `imagegen.analyzer_v2`
- `imagegen.analyzer_v3.arbitration`, `.checkpoint`, `.persistence`, `.pipeline`, `.semantic_first`, `.service`
- `imagegen.nvidia_text`

Имена, которых нет в `imagegen/providers.py`: `attach_exact_sources`, `classify_prop_candidate`, `expand_storyboard_scenes`, `GeminiTextProvider`, `normalize_analysis`, `nvidia_text`, `prioritize_active_story_characters`, `select_story_segments`.

Среди незагружаемых — `test_app`, `test_stable_characters`, `test_analysis_checkpoint`, `test_analysis_source_recovery`, `test_catalog_alias_repair`, `test_character_selection`, `test_source_evidence_ids`.

Что делать: сначала проверить `backup-before-deepseek/` — возможно, удалённые модули лежат там. Если код нужен (анализатор V3 на DeepSeek), вернуть его; если нет — удалить или переписать устаревшие тесты.

## 2. Ошибки Windows: файл занят (8 ошибок)

`PermissionError: [WinError 32]` при удалении временных `.mp4` (`test_mp4_export`, `test_veo_animation`, `test_ken_burns_motion`). Видеофайл остаётся открытым в тесте или ffmpeg. Это ошибка тестов/кода, не логики.

## 3. Устаревшие ожидания

- `SourceImageRejected not raised` — 6 тестов (`test_source_fidelity_retries`): проверка отклонения кадров изменилась.
- `AttributeError: 'Application' object has no attribute 'active_project_lock'` — тест ждёт атрибут, которого нет.
- Несовпадение текста сообщений и значений (`test_voice_workflow`: текст «недостаточно совпадает» и «broad outdoor view»; `test_veo_animation`: ширина 1280 против 1920).
- `KeyError` — 2 теста.

## 4. Остальные падения

По одному-двум тестам в: `test_material_search_real_e2e` (4), `test_text_analysis` (3), `test_composite_reference` (3), `test_science_quality`, `test_source_review_resume`, `test_generation_scene_wire`, `test_voice_editorial`, `test_advisory_image_review`, `test_animation_selection`, `test_forgotten_cities_fidelity_reviewer`, `test_prompt_import`, `test_population_evidence`, `test_compact_staging`, `test_gemini_key_pool`, `test_composition_sequence`, `test_editorial_plans`.

Полный список: `FAIL:` и `ERROR:` в `docs/baseline/before.txt`.

## Порядок исправления

1. Найти и вернуть удалённые модули анализатора (или решить, что они не нужны, и удалить их тесты).
2. Исправить закрытие файлов в тестах монтажа и экспорта.
3. Обновить устаревшие ожидания по одному модулю.
4. Цель — ноль красных тестов, дальше любое красное считать настоящей поломкой.
