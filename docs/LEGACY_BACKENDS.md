# Карта старых бэкендов FrameForge

Проверка рабочего дерева на 11.12.2026. Статический анализ входов, вызовов, условий и тестов. Приложение и установщики не запускались. Фактические настройки установки не проверялись. Базовый результат тестов находится в docs/baseline/stage_11.txt.

**A** — нет вызова из рабочего пути и тестов. Учитываются старые самостоятельные скрипты, если они вызывают друг друга, но отдельно отмечаются установщики и проверочные команды. **B** — осталось в retired или условно пропущенных тестах. **C** — рабочий, опциональный или всё ещё достижимый вход, включая диагностику и запуск. Активный тест нейтрального помощника указан отдельно, чтобы такой помощник не принять за мёртвый транспорт. Наличие имени в конфигурации, сообщении или типе исключения само по себе не доказывает внешний вызов.

## Опорные цепочки

- Анализ сценария: imagegen/server.py, POST /api/projects/{id}/analyse → запись generation с purpose=analysis → imagegen/worker.py:410–477 → script_analysis.analyze → Analyzer → JsonClient DeepSeek → export_to_app_analysis → Worker._save_analysis → storyboard/compact_staging или научный планировщик. Service.settings переводит local/hybrid/groq/nvidia/flow в deepseek при чтении, а save_settings фиксирует deepseek (service.py:449–490).
- Кадры и видео Flow: FrameForge подготавливает промпты и очередь → imagegen/static/frameforge-flow-v1.user.js → integrations/flow-v1/HostedApp.tsx → Flow.upload, Flow.generate.image, Flow.generate.video (HostedApp.tsx:400,500,570,677,695). Python Worker исключает задания, которыми владеет браузер, из обычной локальной обработки (worker.py:151). Вызовы Flow SDK и названия Nano Banana/Omni здесь не означают использование Gemini как анализатора сценария.
- Start.cmd вызывает .venv Python и imagegen.__main__ с рабочим каталогом данных. В штатном завершении __main__.py:54 вызывает RuntimeManager.stop_all. Install.ps1 устанавливает requirements.txt, вызывает imagegen.verify и tests/run_v3_test_system.py hard. Тот же проверочный раннер остаётся входом Test-Hard.ps1 и Test-Full.ps1.
- README.md:3–17 описывает DeepSeek + Flow; строка 5 помечает Groq, Qwen и ComfyUI из старых отчётов как исторические. Это описание основного маршрута, а не гарантия, что все опциональные функции уже отвязаны.

## Groq

- **B — старый клиент и ошибки.** Рабочих groq_assist.py, GroqProvider и analyzer_v3/arbitration.py нет. tests/_retired/test_app_legacy.py, test_v3_groq_arbitration.py, test_narrative_context.py и tests/test_hybrid_analyzer_v2.py с условным пропуском сохраняют старые обращения. providers.py:29, GroqRateLimitError, остаётся именем для этого покрытия. Риск отдельного удаления низкий после архивирования/обновления ссылок; весь providers.py затрагивать нельзя.
- **C по вызывающей оболочке, сломанный канальный транспорт** — VoiceWorkflow → VoiceEditorial.review (voice_workflow.py:664,677; voice_editorial.py:119–135). Обычный проект выходит по проверке профиля. В старом канальном сценарии стоят заглушки StoryAnalyzerV3Pipeline и story_client со значением None; рабочий Groq-запрос по этой ветке не подтверждён. Аналогично канальная ветка narrative_storyboard.py:570–627 сохраняет GroqAssistClient/story_client и метаданные groq_assist. narrative_fidelity.groq_request (строка 93) принимает инъецированный клиент; заменять его из-за имени нельзя без проверки потребителей проверок последовательности. Риск вырезать целиком высокий: рядом общие проверки источника, привязки и озвучка; вынимать только канальные транспортные ветки после проверки входов.
- **Ссылки.** Service.settings/save_settings содержит миграцию и список старых полей. Groq-ввод остался в старой копии imagegen/static/static/app.js:1781–1801; текущий imagegen/static/app.js отправляет deepseek. В Install.ps1 и Start.cmd нет прямого запуска Groq, но imagegen.verify сохраняет старое значение как исключение от проверки локальной модели. В requirements нет отдельного Groq SDK. В HostedApp Groq-транспорта не найдено.

## NVIDIA, текстовый API

- **B — исторический клиент Nemotron.** imagegen/nvidia_text.py отсутствует. tests/_retired/test_nvidia.py, test_nvidia_streaming.py, test_model_routing.py, test_catalog_alias_repair.py, test_source_evidence_ids.py и другие архивные тесты сохраняют старые импорты. Скрипты scripts/verify_two_layer_final_current.py и scripts/smoke_v3_two_layer.py относятся к старому конвейеру; проверочный launcher ещё упоминает V3, поэтому не переносить весь набор V3 по одному совпадению. У NVIDIA API нет прямого вызова из основной ветки DeepSeek, HostedApp и Start.cmd.
- **Сохранить активный контракт.** story_visual_plan.py:42,358,405,680 определяет NvidiaAPIError с fatal_transport=True и использует его при остановке/классификации проверки. Активные tests/test_composition_sequence.py:179 и tests/test_source_review_resume.py:147,155 используют этот тип для проверки поведения при 429; он не (A) и не (B). Удалению старого транспорта не мешает. Переименование возможно только отдельной заменой контракта и тестов. Риск средний.
- **Ссылки.** service.py:455 и 516 мигрирует nvidia и чистит прежние флаги; verify.py:16 различает имя backend при проверке локального рантайма. CUDA в requirements.txt/requirements-gpu.txt, ONNX GPU и NVENC относятся к фактической работе детекторов и рендера. Например, edit export → export_worker.render → h264_nvenc (export_worker.py:158–179), Ken Burns также использует CUDA. Кандидатов на удаление среди GPU-зависимостей по этой карте нет. Риск удаления высокий.

## Gemini, текстовый анализ и отдельные функции Google

- **B — GeminiTextProvider.** Класса нет в imagegen/providers.py; старый импорт и тест адаптера остались в tests/_retired/test_app_legacy.py:20,728. Imagegen/static/static/app.js содержит настройку «Модель Gemini для анализа», но исходная страница подключает /app.js (imagegen/static/index.html:41), серверный STATIC указывает на imagegen/static (server.py:22–43). В текущем маршруте сценарий анализирует DeepSeek. Прямых ссылок в Start.cmd/Install.ps1 на запуск текстового Gemini нет. Удалять только историческую часть; риск низкий.
- **C — Google для изображений и ключи пула. Не удалять.** Worker выбирает прямой GoogleNanoBananaProvider по backend, а /api/health проверяет его при наличии настройки (server.py:266–274). GoogleNanoBananaProvider → GeminiKeyPool.json → generateContent (providers.py:228–246). google_keys.py реализует выбор и смену ключей, cooldown и ошибки; покрывается активным test_gemini_key_pool.py. google_queue.configured_queue → dispatcher используется прямыми клиентами, а HostedApp отдельно использует Flow SDK. GeminiOmniFlashProvider в providers.py:307 — адаптер анимации, его нельзя отождествлять с текстовым Gemini или Omni в HostedApp; активный tests/test_omni_provider.py покрывает Python-адаптер, а рабочих импортов класса в imagegen не найдено. Flow вызывает свой SDK. Этот адаптер не входит в (A) и не относится к предложению по удалению Gemini-текста.
- **C — ревью и настройки, сохранить.** Worker/сервис → final_prompt_review, google_image_reviews, google_reference_reviews → SourceFidelityReviewer → GeminiKeyPool (forgotten_cities/fidelity.py:40–64). VoiceWorkflow → editorial.reference_verdict → durable ReferenceReviews либо SourceFidelityReviewer, с проверкой политики. AUTOMATIC_VISUAL_REVIEWS=False в review_policy.py ограничивает автоматические категории source_image/source_reference/source_prompt; это не основание удалять общий класс, пул или поля. google_text_model служит и ревью, несмотря на имя; google_api_key, google_extra_api_keys, google_model, google_queue и Flow-настройки надо рассматривать независимо. Прямой транспорт использует стандартный HTTP; отдельного Gemini SDK в requirements.txt нет. Риск вырезания высокий.

## ComfyUI

- **C — опциональная локальная генерация.** app.js:679–683 показывает выбор при local_image_generation_enabled; save_settings проверяет режим (service.py:505–507). При отсутствии сохранённой конфигурации код всё ещё задаёт image_backend=comfy и local_image_generation_enabled=True (service.py:429–438); рабочие значения установки не проверялись. Worker.submit-ветка локальной генерации → RuntimeManager.ensure_comfy → ComfyProvider → upload/build_workflow/submit (worker.py:527–546). Worker.monitor восстанавливает запрос через этого же провайдера (worker.py:801–858). /api/health создаёт ComfyProvider даже независимо от выбранного backend; /api/models вызывает models (server.py:251–276). RuntimeManager.stop_all чистит записанный процесс ComfyUI. Браузерный Flow этих вызовов для своих генераций не делает; tests/test_browser_owned_queue.py проверяет отсутствие обращения. Риск высокий до снятия API, очереди, UI и runtime как отдельной функции.
- **C — общая проверка кадра.** Worker._detected_face_count/_detected_person_count/_detected_hand_count → _yolo_count → поиск детекторных файлов и резервный Python/модели ComfyUI (worker.py:907,955–985,1005; detector_process.py). Это и проверка портретов/карточек, и оценка загружаемых кадров, без генерации через ComfyUI. Прежде чем убирать комплект, проверить самостоятельные модели YOLO/InsightFace и детекторный Python на чистой установке. Риск высокий.
- **Ссылки.** providers.py:132–225, build_workflow, связанные классы ошибок и runtime.py:83–103,156–189; service.py defaults, настройки comfy_url, unet, clip, vae, sampler/scheduler, тайм-аут и разрешение; app.js:3467–3474. Install.ps1 выбирает comfy-venv первым кандидатом Python при отсутствии -Python, а verify.py в ветке локальной генерации проверяет исходники и комплект моделей. Start.cmd использует .venv; прямой запуск ComfyUI выполняет RuntimeManager. Не удалять общие Pillow/PyAV/NumPy/ONNX/InsightFace/CUDA как зависимости ComfyUI. HostedApp не запускает ComfyUI. README помечает старые отчёты, но возможность в исходниках осталась.

## Локальная Qwen и llama.cpp

- **A/B — старый локальный анализ сценария.** RuntimeManager.ensure_text (runtime.py:152) теперь no-op. Его найденный вызывающий файл scripts/smoke_v3_two_layer.py:43 — ручной дымовой тест удалённого V3-пайплайна. scripts/repopulate_reference_project.py:8,34 пытается импортировать отсутствующий LlamaCppProvider. tests/test_hybrid_analyzer_v2.py, test_story_analyzer_v2.py и tests/_retired/test_semantic_grounding_v2.py содержат прежние условно отключённые обращения к LlamaCppProvider. verify.py:16–23 сохраняет историческую проверку text_backend/text_model, а RuntimeManager.stop_all и ensure_comfy ещё вызывают очистку старого процесса: эту очистку нельзя считать (A). Риск старых ручных скриптов низкий; риск вынимать запуск/очистку вслепую средний.
- **C — научпоп. Не удалять.** Worker._save_analysis для visual_format=science_atlas → LocalScienceReview (worker.py:615–637) → science_planner.stage → LocalScienceReview.generate_plan и ask_json (science_local_repair.py:42,163) → LlamaServerManager.get_manager/ensure_running → локальный qwen3-vl. Используется для постановки и семантической проверки/ремонта с сохранением результатов. Configure/permit для отдельного платного запроса — другая ветка, не замена локальному контуру. Риск удаления высокий.
- **C — материалы для монтажа.** media-library-panel.mjs:194 → POST /api/projects/{id}/edit/media-folder → MediaFolderWorkflow → media_analysis.start_job (media_folder_workflow.py:101) → analyze_single_segment → LlamaServerManager.ensure_running (media_analysis.py:226–229). Также сервер даёт прямой /edit/media-analysis (server.py:913–922). material-search → material_search.jobs → verify_candidate_with_qwen (jobs.py:384–398), а media_matching.py:784 вызывает ту же проверку при сопоставлении вставок. Рендер потребляет уже подготовленный монтаж, отдельного llama-server в export_worker.render нет. Убирать этот Qwen нельзя без замены анализа материалов. Риск высокий.
- **Ссылки.** MediaAnalysis и LlamaServerManager ищут llama-cuda и модели Qwen3-VL (media_analysis.py:34–82); это отдельный жизненный цикл от старого runtime.ensure_text, text_model/text_url и smoke-скриптов. Старый UI выдаёт local/hybrid; текущий — DeepSeek. requirements-semantic.txt и InstallSemanticFit.ps1 относятся к отдельной локальной функции сходства, а не являются доказательством ненужности Qwen или ONNX. HostedApp llama.cpp не запускает.

## Битый импорт арбитража

Фактический файл — imagegen/analyzer_v3/semantic_verifier.py. SemanticPrePlanningVerifier.verify_document (208) вызывает _run_cloud_verification (278) для старой Groq-проверки, а обработчик except (223–225) импортирует analyzer_v3.arbitration.redact_groq_secrets. Модуля arbitration нет: ошибка облачной проверки маскируется ModuleNotFoundError при обработке исключения. Найденный явный потребитель — tests/test_v3_real_project_flow.py:40,283–297, который пропускается при отсутствии старого pipeline. Действующий Worker/analyzer DeepSeek не вызывает этот класс. Статус (B). Риск переноса отдельного verifier низкий после отвязки пропущенного теста; analyzer_v3/models.py, nlp.py и entities.py входят в общие источниковые ветки, переносить пакет целиком нельзя.

## (A) Кандидаты на первый перенос

1. scripts/repopulate_reference_project.py — ручной скрипт с отсутствующим LlamaCppProvider; вызовов из текущего стартового пути, установщика и тестов не найдено. Риск низкий.
2. scripts/smoke_v3_two_layer.py — ручной smoke с отсутствующими V3-модулями; проверенные Start/Install и Test-Hard/Test-Full его не вызывают. Риск низкий. После него отдельно проверить удаление no-op RuntimeManager.ensure_text, сохранив охранную очистку старого процесса и действующий LlamaServerManager.
3. imagegen/static/static/app.js — вложенная копия UI со старыми текстовыми бэкендами; корневая страница использует imagegen/static/app.js. Перед переносом сверить манифесты упаковки и внешние закладки на вложенный URL. Риск низкий для исходной установки, средний для неизвестных старых сборок. Папку presets целиком под эту рекомендацию не включать.

Отдельная следующая партия (B) — архивные провайдерные тесты и битый verifier после проверки guard-импортов. На этом этапе ничего не переносится.

## Этап 0. Архивирование и блокирующая зависимость

Перенесены без изменения содержимого: scripts/repopulate_reference_project.py → scripts/_retired/repopulate_reference_project.py; scripts/smoke_v3_two_layer.py → scripts/_retired/smoke_v3_two_layer.py; imagegen/static/static/app.js → docs/archive/removed/static-static/app.js. Проверенные Start/Launch/Install и входы текущих тестов не вызывают эти скрипты. pyproject.toml:22–25 включает корневой static, presets и версионные userscript, без шаблона для static/static/app.js. Точка входа index.html:41 загружает /app.js. Штатных ссылок на /static/static не найдено; прямые внешние закладки не проверяемы по репозиторию. У обычного запуска, экспорта и аудита очереди поведение прежнее; старые ручные входы теперь доступны из архива.

analyzer_v3 и условно пропущенные V3-тесты оставлены на месте как единый набор. Проверенная цепочка: запрос паспорта проекта в server.py:238–239 → source_contract.passport (source_contract.py:62–84, по умолчанию include_narrative=True) → causal_passport.build → импорт source_events из forgotten_cities/event_context.py (causal_passport.py:9) → analyzer_v3.nlp, entities, models (event_context.py:33–35). Снятие всего пакета приводит к ModuleNotFoundError при сборке паспорта до анализа содержимого проекта; подключение исторического профиля для этой загрузки не требуется. Те же нейтральные функции участвуют в редакторских проверках (editorial_plans.py:91–100,189) и в проверке привязки участников (domain.py:708,767). Битый импорт в semantic_verifier.py:224 относится к старому исключению Groq и сам по себе не делает остальной пакет мёртвым.

Решение перед следующим переносом: вынести нейтральные типы, разбор текста и классификатор присутствия из analyzer_v3 в рабочий пакет, переподключить общий паспорт/редактор/проверки источника и покрыть обычный проект и научпоп. После исчезновения рабочих импортов переносить оставшийся V3 и его skipIf-тесты вместе. Не заменять рабочий паспорт заглушкой и не добавлять платные вызовы. Очередь этапов остановлена на этой зависимости. Groq, NVIDIA, Gemini API и ComfyUI не менялись.

Итог Python в docs/baseline/stage_12_archive.txt: 1264 теста, 0 failures, 0 errors, 140 skipped — без изменений относительно stage_11. Запрошенная команда Node вышла с кодом 1: тест браузерной фикстуры не дождался запуска временного сервера, а VM-тесты архивного userscript падают на отсутствующем AbortController. Ошибки зафиксированы без изменений тестов и моста. Дополнительные flow-bridge-protocol, flow-busy-retry, flow-hosted-gallery и flow-queue-controls прошли (26 тестов с --test-isolation=none). Рабочий сервер не запускался и не останавливался.

## Этап 12 V3a. Общие зависимости паспорта и NLP

Прямые импорты рабочего кода:

| Потребитель | Символы из прежнего V3 |
|---|---|
| `forgotten_cities/event_context.py:33–35` | `RussianNLPAdapter`; `ANIMAL_KEYWORDS`, `RE_VOICE_ONLY`, `RE_PERCEIVED_VOICE`, `PresenceClassifier`; `MentionIR`, `EntityIR`, `EntityType`, `EventIR`, `SourceSpan`, `SyntacticRole` |
| `forgotten_cities/bible.py:9`, `cloud.py:8` | `DocumentIR`, `SourceSpan` |
| `forgotten_cities/sequences.py:8` | `DocumentIR`, `EventIR`, `SourceSpan` |
| `forgotten_cities/models.py:14`, `source_inventory.py:6,21,45,63`, `structures.py:6,27` | `SourceSpan`; `RussianNLPAdapter` в inventory и structures |

Рабочая цепочка GET паспорта в `server.py` → `source_contract.passport` → `causal_passport.build` → `event_context.source_events` сохраняет прежний разбор видимого присутствия. Проверки источника в `editorial_plans.py` и `domain.py` продолжают пользоваться теми же функциями через inventory и structures.

Перенос включает замыкание зависимостей этих импортов. В `shared_nlp/models.py` вместе с прямыми типами остались `DocumentMode`, `EntityModalityV3`, `CoreferenceStatus`, `PresenceRole`, `VisualPolicy`, `CoreferenceReasonCode`, `EventEntityPresenceIR`, `FactIR`, `SectionIR`, `CoreferenceDecision`, `VisualBeat`. Методы `DocumentIR` используют `InvariantValidator` и `TextCoverageAuditor` из перенесённого validator. NLP-адаптер перенесён вместе с типами `MorphAnalysis`, `TokenInfo`, `SentenceInfo`, `ParsedDocument`. Классификатор использует `RE_PHYSICAL_ACTION` и `inside_direct_speech` с тремя вспомогательными проверками оформления речи. Функции и их тела сохранены. `AnalysisOutcome` и `DocumentModeDecision` нужны только старому V3 и остались там.

Прямые проверки `tests/test_shared_nlp.py` фиксируют координаты и сериализацию исходного фрагмента и отличают прямую речь от видимого действия. Совместимые импорты в V3 на этом шаге нужны старому пакету и ещё запускаемым V3-тестам. Пользовательский маршрут сохраняет прежнее поведение.

## Этап 12 V3b. Архив пакета и старых входов

В `imagegen/_retired/analyzer_v3/` перенесены 19 файлов бывшего пакета, включая `semantic_verifier.py` с историческим битым импортом. Пакет исключён из сборки. В `tests/_retired/` перемещены `test_analysis_checkpoint.py`, `test_document_ir_v3.py`, `test_v3_acceptance_e2e.py`, `test_v3_persistence_ui.py`, `test_v3_real_project_flow.py`, `test_v3_semantic_first.py`, `test_v3_two_layer_audit.py`. `test_document_ir_v3.py` запускался до переноса и покрывал старый классификатор и сегментатор. Его прямая проверка диапазона и точности SourceSpan сохранена в общем тесте. Остальные шесть файлов имели skipIf по отсутствующим модулям. В `scripts/_retired/` перенесены `run_v3_acceptance.py` и `test_lighthouse_story.py`.

Три действующих теста используют `shared_nlp.models`. У старого имени установочного раннера `tests/run_v3_test_system.py` сохранён интерфейс hard/critical/regression/full. Устаревшие имена целевых модулей заменены тестами рабочего паспорта, анимации, раскадровки и проверок источника. Поиск в рабочем коде, тестах, integrations и скриптах за пределами архивов не находит analyzer_v3. В составе пакетов сборки есть shared_nlp, архива нет. Раннер regression проходит 76 тестов, установочный hard — 54. Полный прогон stage_12_v3b: 1203 теста, 0 failures, 0 errors, 86 skipped; убраны 54 прежних пропуска и 10 тестов старого классификатора/сегментатора, одна общая проверка сохранена в shared. Архив фиксирует историческое состояние V3 с отсутствующими зависимостями.

## Проверка Node-моста

Восемь VM-контекстов тестов архивного скрипта получили AbortController и AbortSignal. Два сценария `flow_bridge.spec.mjs` проходят. `flow_controls.spec.mjs` использует временную Python-фикстуру и реальный браузер: тест ждёт появления скрытого option в DOM, использует заранее подтверждённый портрет, имитирует heartbeat и подтверждает check перед start. Сценарий проходит.

Общая запрошенная команда: 20 тестов, 5 прошли, 15 упали, отменённых нет. Все 15 из `flow_v1.spec.mjs`, который проверяет снимок 0.1.123. Моки стартуют очередь без обязательного pong или lease. Проверка с добавлением обоих ответов на временной копии нашла дополнительные расхождения: протокол требует заполненного снимка исходного изображения для Veo и обновлённых ответов API постановки и импорта; старые ожидания по порядку сообщений и форме данных остаются красными. Действующий userscript 0.1.150 не менялся. Дополнительные современные наборы протокола контроля очереди, занятости и галереи — 26 из 26.

Красные сценарии архивной VM-фикстуры:

- pause keeps single runner and drains result into exact scene
- unconfirmed generation is not resubmitted after restart
- edited stale scene is regenerated even when its id remains in local done history
- result from an unrelated origin cannot upload into FF
- switching projects retains the earlier unfinished result
- props queue processes in order (characters -> locations -> props -> scenes) and attaches mediaId only to scenes with active prop
- Veo 3.1 Lite animation pipeline: jobs -> model veo-3.1-lite -> video/mp4 -> upload -> idempotent
- Economy mode enforces max 5 Veo jobs in userscript
- Selective Veo card flow handles progress and error messages safely
- uses the Flow image model explicitly selected in FrameForge settings
- ERR_GEN_FAILED on Pro retries the identical job once on Nano Banana 2
- an SDK rejection mislabeled as a result retries once, records the failed frame and completes the queue
- existing FrameForge scene is imported once and becomes Veo first-frame media
- locked character reference is automatically imported into Flow on empty state/reload
- pending result from Flow is recovered and uploaded on startup without re-generation

## Этап 12. Состояние удаления бэкендов

### Groq

Основной маршрут `server.py` → Worker анализа → `script_analysis` → DeepSeek не использует Groq. Сетевого клиента, ключевых полей в активном UI, отдельной зависимости в requirements и пускового кода в Install нет. Перенос `tests/test_hybrid_analyzer_v2.py` целиком сохраняет тесты старого пропускаемого V2/Hybrid. Также перенесён `tests/test_story_analyzer_v2.py` со старой маршрутизацией Local/Groq. Классы обоих файлов пропускались из-за отсутствующего analyzer_v2. Единственное обращение к `providers.GroqRateLimitError` вне архива было в файле Hybrid, поэтому класс удалён. Прежние имена в нормализации настроек оставлены для открытия старых конфигураций.

Обнаружен отдельный дефект функции «Содержание кадров» по озвучке. `VoiceWorkflow.prepare` → `prepare_general_focus` (`voice_workflow.py:326,436`) вызывает `story_client = None` как функцию на строке 457 ещё до недостижимой ветки Groq. Условная попытка создать отсутствующий GroqAssistClient убрана; этот путь всё ещё требует отдельного решения. Для исторического narrative storyboard у `prepare_narrative` есть аналогичный вызов на строке 512. `narrative_storyboard.review_analysis` также сохранил недостижимый Groq-код, а вызывающего входа из продукта для этой функции не найдено. Замена озвучки и ревью требует отдельного решения: явно вернуть сообщение о недоступности пересборки содержания кадров, сохранив обычное выравнивание и работу с существующим монтажом. Платные вызовы для этого не нужны.

### NVIDIA API — остановка на контракте проверки

Реализации `nvidia_text` в рабочем дереве уже нет. Вызов проверки монтажа `story_visual_plan.compile_scenes` → `request_adapter` → выбор транспорта по модели и `NvidiaAPIError` (`story_visual_plan.py:42,358,405,445–457,619–680`) сохраняет частично готовые кадры и классифицирует HTTP 429 как недоступность провайдера. `frame_sequence_review.request_adapter` также распознаёт этот интерфейс, покрытый `test_composition_sequence` и `test_source_review_resume`. Живого NVIDIA-клиента в основном анализе DeepSeek не найдено. UI-ветка содержания кадров по озвучке вызывает подготовку этого контракта, но штатный клиент в ней уже отсутствует. Воспроизводимость поддержки инъецированного клиента подтверждают тесты; работа внешнего NVIDIA API не подтверждена. Предложение: заменить имя модели в этих общих проверках абстракцией возможности клиента и выделить нейтральное исключение остановки при сбое транспорта. Сохранить кэш частичного результата, поведение 429 и NVIDIA CUDA/NVENC. До решения ветки проверок, UI и код совместимости не менялись.

### Gemini API — остановка на локальном исполнителе и ревью

`Worker` (`worker.py:488–506`) → `GoogleNanoBananaProvider` (`providers.py`) → `GeminiKeyPool` выполняет прямую генерацию; `server.py:266–274` диагностирует пул. `Application` запускает `GoogleQueueWorker` (`server.py:112–113`), который вызывает `Service.resume_google_image_reviews`, `resume_google_reference_reviews` и `resume_google_source_batches` (`google_queue.py:541–543`). `VoiceEditorial.reference_verdict` (`voice_editorial.py:574–596`) может перейти к `ReferenceReviews` или `SourceFidelityReviewer` с внутренним пулом. Ограничение автоматического ревью в текущей политике не делает эти маршруты удаляемыми без проверки.

Предложение: диагностика и ручные входы явно сообщают, что прямой Gemini отключён. Для нового изображения предлагается Flow. Состояния и сохранённые результаты прежних generation/job остаются читаемыми. Очередь не принимает новые прямые вызовы и не подменяет их платным транспортом. Старые незавершённые задания не перезапускаются автоматически. Для операторской проверки остаётся ручная разметка. Маршруты Flow SDK, Nano Banana и Omni/Veo внутри Flow относятся к другой интеграции.

### ComfyUI — остановка на исполнителе и резерве детекторов

`app.js:679–683,3470` → `Service.save_settings` → `Worker` (`worker.py:527–546,801–858`) → `RuntimeManager.ensure_comfy` → `ComfyProvider.submit` и восстановление работы. В `server.py:254–276` активны health и API моделей. `Worker._yolo_count` и `_bundled_detector_count` используют Comfy-окружение как резерв для общих детекторов (`worker.py:907–1005`). Установщик учитывает этот Python как возможный интерпретатор.

Предложение: выставить Flow по умолчанию и явно отключить локальный Comfy-исполнитель, сохранив чтение прежних результатов, затем проверить независимый комплект YOLO/InsightFace и только после этого убрать резерв и конфигурацию ComfyUI. Самостоятельные детекторы, Qwen/llama.cpp и NVENC входят в рабочие цепочки. UI, Install и активные обработчики этих заблокированных функций остаются на месте до решения.


На одноразовой синтетической SQLite проверено, что Service.detail после повторного открытия возвращает завершённые генерации с прежними идентификаторами Gemini и ComfyUI и сохраняет тип исполнителя в snapshot. Схема и диспетчер этих бэкендов в этом этапе не менялись.

### Результат полного прогона Groq

В первом прогоне один тест сравнивал полное время двух загрузок с порогом 1,5 секунды и получил 2,447 секунды. Отдельно он прошёл. Коммит 2939fef заменил порог на проверку одновременного входа в два валидатора. Модуль прошёл, а принудительная сериализация на тестовом двойнике привела к ожидаемому падению. Один промежуточный повтор прервало обновление Codex.

Завершённый повтор зафиксирован в docs/baseline/stage_12_groq.txt: 1119 тестов, 0 failures, 0 errors, 2 skipped. Два перенесённых модуля V2 содержали 84 прежних пропуска. По NVIDIA API, Gemini API и ComfyUI изменена только карта зависимостей, отдельных прогонов для них не было.

## C2. Транспорт проверки монтажа

HTTP 429, таймауты и ошибки соединения возвращают типизированный статус provider_unavailable с partial и missing. Частичная проверка сохраняется для повторного запуска, публикация плана требует полного результата. Адаптер выбирает изолированный транспорт по возможности клиента.

В пересборке содержания по озвучке два входа вызывают заглушку story_client=None. Минимальная отдельная правка: передать доступный клиент явно, а при его отсутствии сообщить о недоступности только пересборки, сохранив выравнивание и прежний монтаж. Инициализация этого клиента не менялась.

## C3. Gemini API

Прямые провайдеры, текстовая проверка и пул возвращают сообщение об отключении. Фоновый запуск старой очереди удалён из запуска приложения. Старый диспетчер и сетевые реализации перенесены в архив. Общий ledger остаётся для паузы и лимитов Flow и чтения истории. Диспетчер отправки и запись новых прямых заданий перенесены в архив. В действующем ledger оба входа возвращают явный статус отключения. Ручное ревью использует прежние отдельные обработчики. Тесты транспорта Gemini перемещены в tests/_retired.

## C4. ComfyUI и детекторы

Прямой генератор, диагностика моделей и запуск ComfyUI завершаются явным статусом отключения до обращения к сети или запуску процесса. Состояния выполненных заданий читаются через прежнюю схему. Сетевой протокол ComfyUI, пусковой код и его тесты сохранены в архиве.

Автономный Python из конфигурации детекторов провёл инференс YOLO на локальной модели с синтетическим изображением, CUDA и заблокированным сетевым соединением. В основной venv есть InsightFace и ONNX Runtime, но комплект buffalo_l вне защищённого каталога данных и прежнего окружения не найден. Запуск автономного InsightFace с реальной моделью не подтверждён. При отсутствии модели возвращается ошибка недоступности детектора, загрузка модели не запускается. Резерв детекторов сохранён.

### Проверки C2–C4

Импорты server, service и worker прошли на каждом этапе. Целевые прогоны: C2 — 72 теста, C3 — 69 с одним пропуском, C4 — 95. Полный прогон после C4 — 1104 теста, 0 падений, 0 ошибок, 2 пропуска. После финального переноса диспетчера прошли 15 целевых тестов, включая отключение сетевых вызовов, лимиты Flow и повторное открытие синтетического проекта со старыми записями gemini и comfyui.

Параллельный Node-прогон дал 118 из 172 и два дополнительных тайм-аута запуска браузерных фикстур. Оба сценария прошли при изолированном повторе. Полный Node-прогон без Python-набора дал 121 из 172 и 51 известное падение. Имена всех 51 входят в исходный список из 52.

## Этап 14. Вывод voice-first

Сохранённые narration_timeline экспортируются через legacy_narration_export. Сериализатор записи процесса вынесен в voice_history. Схема БД не менялась. GET старых записей и версий плана сохранены. Запуск, продолжение, пересборка, применение старых вариантов плана и автосборка через /voice возвращают HTTP 410. Продолжение текстового разбора осталось. Неактивные старые задания не блокируют обслуживание проекта.

Кнопка запуска проекта передаёт выбранное число кадров в /analyse. Фоновый VoiceWorkflow, интерфейс voice-first и связанные тесты перенесены в архив. Функции для контрактов кадров, проверки участников и старых метаданных в смешанных модулях оставлены. /edit/voice-fit, распознавание, выравнивание и сборка научпопа не менялись.

Этапы: совместимость экспорта — 24 теста, API — 29, архив — 77. Проверка интерфейса подтвердила передачу выбранного числа кадров в /analyse и тайминги монтажа. Полный Python-прогон: 1055 тестов, 0 падений, 0 ошибок, 2 пропуска. Node: 172 теста, 121 прошёл, 51 известное падение. Список падений совпадает со stage_13_node_standalone.


## Решение: код «Забытых городов» оставлен намеренно

Дата: 2026-12-11. Пресет скрыт в интерфейсе (коммит 613eb08) и не используется новыми проектами. Пакет `imagegen/forgotten_cities/` и его упоминания в рабочем пути (промпты, очередь Flow, `Service.detail()`, ветка `profile_type === 'forgotten_cities'` в userscript) не удаляются: они сплетены с очередью, а автоматических проверок моста мало (51 красный Node-тест). Старые проекты открываются как раньше.

Карта зависимостей (по разбору Codex):
- Пакет: `event_context`, `source_inventory`, `physical_evidence`, `structures` содержат общую обработку текста; `prompts`, `grounding`, `references`, `fidelity`, `retries` смешивают общее и логику пресета; `preflight`, `continuity`, `lifecycle` вызываются из веток старого профиля.
- Рабочий путь Python: `domain.py`, `generation_scene.py`, `mode_policy.py`, `service.py`, `server.py`, `source_contract`, `editorial_plans`, `narrative_*`, `story_*`.
- UI и мост: профильный блок в `app.js`; ветка userscript пропускает общий проход по эталонам. Подмена типа профиля в ответе API изменила бы маршрут очереди.
- Чтение старых данных: тип профиля, `analysis_metadata.forgotten_cities`, `v3_metadata`, результаты проверок и привязки эталонов.
- Тесты: профиль служит фикстурой для общих инвариантов в `test_editorial_plans`, `test_narration_expansion`, `test_participant_identity`, `test_source_prompt_guards`; переносить файлы целиком нельзя.

Если когда-нибудь решат убрать: сначала переходный режим (новые команды для проекта с этим профилем отклонять сообщением, принятые задания принимать по существующим привязкам, тип профиля в API не подменять, userscript не менять), потом выделение общих функций в нейтральный модуль, потом архив. `service.py` (около 6 146 строк) тоже не разделяется без отдельной причины.