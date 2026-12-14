# Красные тесты FrameForge

В stage_7.txt — 60 записей (14 FAIL, 46 ERROR), 57 уникальных модулей/методов. Камера записана под двумя именами импорта, один метод анализа — тремя subtest. Ошибка импорта считается на уровне модуля. В stage_7 нет WinError 32: обе записи камеры вызваны ошибкой NVENC EINVAL, а не блокировкой SQLite. Случаев (c) для подтверждённого исправления нет.

Классы: (a) прежний стек, (b) остаток режима или связанного автоматического ревью, (c) Windows-блокировка временного файла, (d) кандидат в дефект актуальной логики, (e) устаревшее ожидание или фикстура. Для (d) код и ожидания сохранены до решения пользователя.

| Строка | Модуль | Тест | Класс | Причина |
| --- | --- | --- | --- | --- |
| 40 | test_advisory_image_review | test_flow_api_upload_saves_on_quota_or_uncertainty_and_survives_reload | (e) | Ожидает отсутствующий автоматический вердикт source_fidelity_review. |
| 53 | test_advisory_image_review | test_worker_saves_on_detector_and_reviewer_failure | (e) | Ожидает отсутствующий автоматический вердикт source_fidelity_review. |
| 66 | test_analysis_source_recovery | test_analysis_source_recovery | (a) | Удалён прежний импорт attach_exact_sources. |
| 81 | test_animation_selection | test_camera_rules_and_six_percent_boundaries | (e) | NVENC EINVAL на тестовом видео 100×100. |
| 119 | test_catalog_alias_repair | test_catalog_alias_repair | (a) | Удалён прежний импорт imagegen.nvidia_text. |
| 134 | test_character_selection | test_character_selection | (a) | Удалён прежний импорт prioritize_active_story_characters. |
| 150 | test_composite_reference | test_scene_composite_reference_multi_ref_scene_5 | (e) | Жёсткий ID сцены из прежней базы. |
| 165 | test_composite_reference | test_scene_composite_reference_single_ref_scene | (e) | Жёсткий ID сцены из прежней базы. |
| 180 | test_composite_reference | test_server_dispatch_composite_reference_endpoint | (e) | HTTP-тест перешёл на временную фикстуру вместо жёсткого ID. |
| 198 | test_composition_sequence | test_provider_limit_stops_sequence_without_content_repair | (a) | Класс ошибки брался из удалённого NVIDIA-модуля. |
| 208 | test_coreference_v3 | test_coreference_v3 | (a) | Удалён прежний импорт imagegen.analyzer_v3.pipeline. |
| 223 | test_daniel_regression | test_daniel_regression | (a) | Удалён прежний импорт expand_storyboard_scenes. |
| 239 | test_editorial_plans | test_same_measurement_cannot_transfer_a_door_check_to_a_shaft | (b) | Старый исторический каталог и неполный план источника. |
| 255 | test_entities_facts_v3 | test_entities_facts_v3 | (a) | Удалён прежний импорт imagegen.analyzer_v3.pipeline. |
| 270 | test_gemini_key_pool | test_actual_source_reviewer_uses_pool_without_bypassing_verdict | (e) | Автоматический вызов Gemini отключён политикой продукта. |
| 283 | test_global_coreference | test_global_coreference | (a) | Удалён прежний импорт imagegen.analyzer_v2. |
| 298 | test_animation_selection | test_camera_rules_and_six_percent_boundaries | (e) | Та же камера и EINVAL, второе имя импорта. |
| 336 | test_material_search_real_e2e | test_full_pipeline_real_mp4_and_rollback | (e) | Все видеоклипы фикстуры защищены от замены; в тестах экспорта также ожидалось полноэкранное фото без появления. |
| 352 | test_material_search_real_e2e | test_multi_tenant_project_isolation | (e) | Все видеоклипы фикстуры защищены от замены; в тестах экспорта также ожидалось полноэкранное фото без появления. |
| 368 | test_material_search_real_e2e | test_rollback_preserves_manual_edits | (e) | Все видеоклипы фикстуры защищены от замены; в тестах экспорта также ожидалось полноэкранное фото без появления. |
| 384 | test_material_search_real_e2e | test_worker_driven_queue_verification_and_protection | (e) | Все видеоклипы фикстуры защищены от замены; в тестах экспорта также ожидалось полноэкранное фото без появления. |
| 401 | test_model_routing | test_model_routing | (a) | Удалён прежний импорт nvidia_text. |
| 416 | test_narrative_anchor_regression | test_narrative_anchor_regression | (a) | Удалён прежний импорт select_story_segments. |
| 431 | test_narrative_context | test_narrative_context | (a) | Удалён прежний импорт imagegen.nvidia_text. |
| 446 | test_prop_importance | test_prop_importance | (a) | Удалён прежний импорт classify_prop_candidate. |
| 462 | test_props_continuity | test_props_continuity | (a) | Удалён прежний импорт normalize_analysis. |
| 477 | test_scene_contract_matrix | test_scene_contract_matrix | (a) | Удалён прежний импорт prioritize_active_story_characters. |
| 493 | test_science_quality | test_semantic_review_repairs_before_caching_or_applying | (d) | Семантический ремонт принял один из двух кадров. |
| 509 | test_semantic_grounding_v2 | test_semantic_grounding_v2 | (a) | Удалён прежний импорт imagegen.analyzer_v2. |
| 524 | test_source_evidence_ids | test_source_evidence_ids | (a) | Удалён прежний импорт imagegen.nvidia_text. |
| 539 | test_source_review_resume | test_parallel_provider_failure_starts_no_more_than_four_frames | (a) | Класс ошибки брался из удалённого NVIDIA-модуля. |
| 549 | test_source_review_resume | test_serial_rate_limit_stops_without_semantic_retry | (a) | Класс ошибки брался из удалённого NVIDIA-модуля. |
| 559 | test_stable_characters | test_stable_characters | (a) | Удалён прежний импорт prioritize_active_story_characters. |
| 575 | test_story_audit | test_audit_does_not_replace_inhabited_city_with_empty_ruins | (b) | Старое поле исторического режима city_population отсутствует. |
| 586 | test_story_bible_preflight | test_story_bible_preflight | (a) | Удалён прежний импорт expand_storyboard_scenes. |
| 602 | test_story_points_1_2 | test_story_points_1_2 | (a) | Удалён прежний импорт imagegen.nvidia_text. |
| 617 | test_text_analysis | test_worker_text_route_does_not_read_old_voice_workflow | (a) | Мок NVIDIA вместо текущего DeepSeek staging. |
| 633 | test_text_analysis | test_worker_text_route_does_not_read_old_voice_workflow | (a) | Мок NVIDIA, подслучай старого канала. |
| 650 | test_text_analysis | test_worker_text_route_does_not_read_old_voice_workflow | (a) | Мок NVIDIA, подслучай другого канала. |
| 667 | test_v3_critical_contracts | test_v3_critical_contracts | (a) | Удалён прежний импорт imagegen.analyzer_v3.pipeline. |
| 682 | test_v3_entity_reference_updates | test_v3_entity_reference_updates | (a) | Удалён прежний импорт imagegen.analyzer_v3.semantic_first. |
| 697 | test_v3_event_planner | test_v3_event_planner | (a) | Удалён прежний импорт imagegen.analyzer_v3.pipeline. |
| 712 | test_v3_grounding | test_v3_grounding | (a) | Удалён прежний импорт imagegen.analyzer_v3.pipeline. |
| 727 | test_voice_editorial | test_incomplete_review_cannot_change_scenes | (a) | Мок удалённого арбитража Groq. |
| 743 | test_voice_editorial | test_second_review_repairs_invalid_people_and_preserves_voice_intervals | (a) | Мок удалённого арбитража Groq. |
| 760 | test_voice_workflow | test_required_references_are_cast_selected_and_locked_automatically | (e) | Тест ожидал автоматическое закрепление вместо ручного выбора. |
| 774 | test_compact_staging | test_bad_mapping_is_not_cached_or_applied | (d) | Результат публикации/кэширования при неверном сопоставлении расходится с инвариантом теста. |
| 792 | test_generation_scene_wire | test_exact_prompt_is_required_and_long_input_is_not_cut | (d) | Проверка обязательного или слишком длинного промпта не получает ожидаемый отказ. |
| 803 | test_generation_scene_wire | test_named_actor_is_not_counted_twice_as_episodic | (d) | После связывания персонажа список анонимных участников пуст, ожидается один. |
| 813 | test_population_evidence | test_new_projection_records_count_provenance_and_covers_source | (e) | Жёсткое ожидание storyboard/4, текущий формат /8. |
| 828 | test_science_quality | test_unresolved_review_has_one_repair_and_no_paid_arbitration | (d) | Число вызовов ремонта 4 вместо ожидаемых 2. |
| 838 | test_source_fidelity_retries | test_batch_replay_keeps_budget_and_explicit_new_single_request_resets_it | (b) | Ожидается отменённое автоматическое отклонение и повтор. |
| 851 | test_source_fidelity_retries | test_duplicate_upload_reload_and_scene_context_budget | (b) | Ожидается отменённое автоматическое отклонение и повтор. |
| 865 | test_source_fidelity_retries | test_new_request_with_identical_pixels_is_bounded_but_reupload_is_free | (b) | Ожидается отменённое автоматическое отклонение и повтор. |
| 879 | test_source_fidelity_retries | test_rejected_images_and_reasons_are_archived_without_new_jobs | (b) | Ожидается отменённое автоматическое отклонение и повтор. |
| 892 | test_source_fidelity_retries | test_third_rejection_fails_only_selected_queued_scene | (b) | Ожидается отменённое автоматическое отклонение и повтор. |
| 906 | test_source_fidelity_retries | test_uncertainty_and_quota_do_not_consume_attempt_or_trigger_retry | (b) | Ожидается автоматический unverified вместо manual_review_required. |
| 919 | test_source_fidelity_retries | test_worker_reuses_job_with_corrected_prompt_then_stops | (b) | Ожидается отменённое автоматическое отклонение и повтор. |
| 933 | test_voice_workflow | test_city_reference_does_not_turn_source_into_interior_or_adobe | (b) | Ожидается формулировка исторического канала broad outdoor view. |
| 957 | test_voice_workflow | test_mismatching_narration_does_not_replace_scenes | (e) | Изменился текст отказа при несовпадении озвучки. |

## (d) Воспроизведение и предлагаемые правки

Запускать из корня посредством venv Python, по одному указанному модулю. Конкретные тесты указаны в таблице выше.

- tests.test_compact_staging. Проверить, попало ли неверное сопоставление в кэш или сохранены только валидные соседние кадры. Если в кэше есть неверная запись, валидировать привязку до записи и перед применением. Для публикации неполной пачки нужен явный контракт.
- tests.test_generation_scene_wire. Сверить размер в единицах Flow и обязательные поля wire перед упаковкой; при превышении вернуть явную ошибку без обрезания. Для эпизодических участников отдельно сравнить подписанный список источника, cast ID и результат нормализации, сохраняя анонимного соседа при дедупликации именованного.
- tests.test_science_quality. Уточнить, допустимо ли частичное принятие и сколько вызовов ремонта допускается. Проверить инвариант, что неподтверждённый кадр не публикуется и валидный сосед не теряется. Научпоп не меняли.

## Переносы

Файлы в tests/_retired сохранены через git mv. Для смешанных модулей актуальные методы сохранены в активном файле.

- Удалённые адаптеры imagegen/providers: test_analysis_source_recovery.py, test_character_selection.py, test_daniel_regression.py, test_narrative_anchor_regression.py, test_prop_importance.py, test_props_continuity.py, test_scene_contract_matrix.py, test_stable_characters.py, test_story_bible_preflight.py.
- Удалённый API NVIDIA: test_catalog_alias_repair.py, test_narrative_context.py, test_source_evidence_ids.py, test_story_points_1_2.py; из test_model_routing.py перенесена NVIDIA-маршрутизация.
- Снятый pipeline V2/V3: test_global_coreference.py, test_semantic_grounding_v2.py, test_coreference_v3.py, test_entities_facts_v3.py, test_v3_critical_contracts.py, test_v3_entity_reference_updates.py, test_v3_event_planner.py, test_v3_grounding.py.
- Удалённый Groq-арбитраж: из test_voice_editorial.py перенесены test_incomplete_review_cannot_change_scenes и test_second_review_repairs_invalid_people_and_preserves_voice_intervals.
- Отменённые автоматические отказы и повторы: test_source_fidelity_retries.py.
- Исторические сценарии: из test_editorial_plans.py перенесён test_same_measurement_cannot_transfer_a_door_check_to_a_shaft, из test_story_audit.py — test_audit_does_not_replace_inhabited_city_with_empty_ruins, из test_voice_workflow.py — test_city_reference_does_not_turn_source_into_interior_or_adobe.

## Полный прогон stage_8

1254 теста за 378,621 с. Сравнение со stage_7: 14 → 4 failures, 46 → 1 errors, 140 → 140 skipped, 57 → 5 уникальных красных записей. Новых упавших тестов нет. Все пять оставшихся записей относятся к (d). WinError 32 не возник и в повторном полном прогоне. Исправления (a), (b) и (e) сохранены отдельными коммитами; сверка не потребовала правок кода продукта.

## Stage 10. Повторное воспроизведение пяти случаев

Каждый указанный тест воспроизведён отдельно на исходном коде до исправлений. Две дополнительные регрессии также проверены до и после правок.

| Тест | Фактическая причина и решение |
| --- | --- |
| test_exact_prompt_is_required_and_long_input_is_not_cut | Подтверждено. Проверенный wire использовал 11000 вместо общего бюджета Flow 3600 и измерял Python-символы. Компиляция отклоняет пустое обязательное описание и переполнение в UTF-16; проверка передачи отклоняет пустой промпт и превышение фактического предела 4000. Обязательное содержание сохраняется в контракте целиком. Добавлена регрессия с пустым описанием и символами, занимающими две единицы UTF-16. |
| test_named_actor_is_not_counted_twice_as_episodic | Расхождение. expected_people=2, один эпизодический участник, имя Бориса проходят; падает последняя проверка len(references): 0 вместо 1. Фикстура использует mode=illustration, у которого imagegen/mode_policy.py отключает референсы. Сохранить текущую политику; отдельно согласовать проверку портрета в режиме с референсами. Тест и продуктовый код для этого случая сохранены. |
| test_bad_mapping_is_not_cached_or_applied | Подтверждено. Сырой ответ и пустой результат ремонта записывались в draft. Теперь сохраняются только валидные назначения, включая валидных соседей до вызова ремонта. Неполная пачка сохраняет принятые назначения для повторной попытки и не публикуется в анализ. Добавлена регрессия на сохранение только валидного соседа при сбое ремонта. |
| test_unresolved_review_has_one_repair_and_no_paid_arbitration | Расхождение. Фактически 2 вызова при ожидании 4: первичный план и ревью. Фикстура не задаёт local_review с generate_plan. imagegen/science_planner.py:405–406 ограничивает этот путь одной итерацией; второй раунд допускает с локальным генератором. Удвоение не воспроизведено. Согласовать отдельную локальную фикстуру для проверки единственного ремонта и отсутствия платного арбитража. |
| test_semantic_review_repairs_before_caching_or_applying | Расхождение. Из первого ответа принят кадр 2, кадр 1 отклонён ревью; затем AnalysisError «Принято и сохранено 1 из 2». Исправленный ответ фикстуры не запрашивается, поскольку нет локального генератора ремонта. Согласовать тест с отдельно инъецируемым локальным контуром, где отклонённый кадр не входит в принятую запись и подтверждённый сосед сохраняется. Поведение научпопа оставлено прежним. |

Сравнение полного прогона: stage_9 — 1262 теста, 4 failures, 1 error, 140 skipped. Первый stage_10 — 1264 теста, 2 failures, 8 errors, 140 skipped; семь дополнительных записей приходятся на cudaErrorUnknown, четыре уникальных теста рендера. Все четыре прошли при отдельной перепроверке. Повторный полный stage_10_retry — 1264 теста, 2 failures, 1 error, 140 skipped. Все три оставшихся красных сценария присутствовали в stage_9. Первый лог сохранён под исходным именем, поскольку Windows удерживает его открытым; сверенный повторный лог приложен отдельно.

## Stage 11. Актуальные фикстуры

- test_named_actor_is_not_counted_twice_as_episodic проверяет сохранение одного эпизодического участника и общее число людей в двух режимах. В «Иллюстрации» портрет отключён; в режиме персонажей единственный референс привязан к ID именованного актёра.
- test_unresolved_review_has_one_repair_and_no_paid_arbitration проверяет два локальных построения (первичное и один ремонт), два локальных ревью и ноль платных вызовов. Повторный план запрашивается только для отклонённой сцены, в принятой части черновика остаётся её валидный сосед.
- test_semantic_review_repairs_before_caching_or_applying проверяет отсутствие опубликованного кэша до повторного ревью, неизменность исходного анализа, сохранение валидного соседа и повторное использование принятого плана без вызова моделей.

Оба модуля прошли отдельно (11 + 15). Полный stage_11: 1264 теста за 417,038 с, 0 failures, 0 errors, 140 skipped. В stage_10_retry при тех же 1264 тестах и 140 пропусках были 2 failures и 1 error. Новых падений нет. Код приложения на этапе не менялся.
