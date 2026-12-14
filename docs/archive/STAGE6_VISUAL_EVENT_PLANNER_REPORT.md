# Отчет о реализации Этапа 6: Visual Event Planner (Планировщик визуальных событий)

> [!IMPORTANT]
> **Этап 6 полностью реализован, доработан по всем замечаниям и успешно верифицирован.**
> В Story Analyzer V3 внедрен компонент `VisualEventPlanner`, формирующий неизменяемый `VisualEventPlan` поверх готового `DocumentIR`:
> - `DocumentIR`, факты, присутствия и кореференции **не модифицируются**.
> - Каждое решение о кадре содержит **полный provenance**: `event_id`, точный `SourceSpan`, `source_fact_ids`, `entity_ids`, коды причин отбора (`selection_reason_codes`) и обоснование (`selection_rationale`).
> - Граф событий `EventGraph` строится **исключительно из существующих `EventIR`** с поддержкой темпоральных, причинно-следственных (`CAUSAL_CONSEQUENCE`), диалоговых (`DIALOGUE_CONTINUATION`) и субъектных (`ACTOR_CONTINUATION`) связей.
> - `EventSelector` применяет бюджет кадров, строгий хронологический порядок, устранение дублей и квоты по типам документов (`NARRATIVE`, `FACT_LIST`, `MULTI_SUBJECT_REVIEW`, `MIXED`).
> - `VisualSafetyFramingEngine` строго запрещает показ `VOICE_ONLY`, `DEPICTED`, `MENTIONED`, `PERCEIVED_VOICE` и `DECEASED_MENTION` в качестве физических персонажей на сцене, генерируя безопасные политики: `PROP_DETAIL`, `DEPICTED_MEDIUM`, `REACTION_OF_CONFIRMED_CHARACTER`, `SILHOUETTE_WITHOUT_IDENTITY`, `EMPTY_LOCATION`.
> - `QwenVisualDetailer` оснащен **Structured Outputs (JSON Schema)** для поддерживающих провайдеров, строгой локальной **fail-closed валидацией** структуры JSON, обязательных полей, отсутствия лишних полей, допустимых enum (`shot_type`, `camera_angle`), а также **усиленной семантической проверкой**:
>   - Универсальный запрет любых выдуманных антропонимов любого вида (проверено на имени «Игорь»).
>   - Запрет местоименных физических действий («он/она/они стоит, идёт, смотрит, сидит, подходит, в центре...») для кадров с `non_physical_entity_ids` и безопасными политиками кадрирования (проверено на фразе «Он стоит в центре комнаты»).
>   - Описание действия (`visual_action_description`) формируется детерминированно из `EventIR`.
> - Реализован адаптер `V3QwenVisualDetailer` с настройками, компактным payload, JSON-схемой, учетом токенов и fallback при любых ошибках.
> - Все 648 тестов репозитория проходят со 100% успехом (648/648 PASS).
> - Контрольная сумма базы данных `data/app.sqlite` полностью сохранена.

---

## 1. Сводка результатов верификации

| Проверка / Набор тестов | Команда запуска | Результат | Статус |
| :--- | :--- | :--- | :--- |
| **Stage 6 Visual Event Planner Tests (20 тестов)** | `.\.venv\Scripts\python.exe -m unittest tests/test_v3_event_planner.py` | **20 / 20 passed** (0.491s) | :white_check_mark: ПРИНЯТО |
| **V3 Regression Suite** | `.\.venv\Scripts\python.exe tests/run_v3_test_system.py regression` | **99 / 99 passed** (2.672s) | :white_check_mark: ПРИНЯТО |
| **Critical Contracts** | `.\.venv\Scripts\python.exe tests/run_v3_test_system.py critical` | **7 / 7 passed** (0.405s) | :white_check_mark: ПРИНЯТО |
| **Full Repository Test Suite** | `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"` | **648 / 648 passed** (207.468s) | :white_check_mark: ПРИНЯТО |
| **Целостность `data/app.sqlite`** | `Get-FileHash data/app.sqlite -Algorithm SHA256` | `A6AB470331D33868C97B9BAA1D7A33F89EC2A5248F2704BDB5CFF6EC08EE62F1` | :white_check_mark: СОХРАНЕНА |

---

## 2. Архитектура Visual Event Planner

```mermaid
flowchart TD
    subgraph ImmutableIR["Неизменяемый DocumentIR (V3)"]
        DOC["DocumentIR\n(Events, Entities, Presences, Facts, Coreferences)"]
    end

    subgraph EventGraphLayer["1. Построение EventGraph (event_graph.py)"]
        DOC --> EG["EventGraphBuilder.build_graph(doc_ir)"]
        EG --> NODES["EventNode\n(importance_score, node_type, climax, actor_ids)"]
        EG --> EDGES["EventEdge\n(TEMPORAL, CAUSAL, DIALOGUE, ACTOR_CONTINUITY)"]
    end

    subgraph SelectionLayer["2. Отбор и бюджетирование (selector.py)"]
        NODES --> SEL{"EventSelector\n(Бюджет K, Pacing, Coverage)"}
        SEL --> M1["Опорные вехи: Экспозиция + Финал"]
        SEL --> M2["Покрытие ключевых персонажей (Primary Actors)"]
        SEL --> M3["Кульминации и фактологические квоты"]
        SEL --> M4["Хронологическая сортировка (event_index ↑)"]
    end

    subgraph SafetyFraming["3. Visual Safety Framing (framing.py)"]
        M4 --> FRAME["VisualSafetyFramingEngine"]
        FRAME -->|"Физический актер"| POL1["PHYSICAL_ACTOR\n(Establishing / Medium / Closeup)"]
        FRAME -->|"Голос по телефону/рации"| POL2["PROP_DETAIL / REACTION_OF_CONFIRMED_CHARACTER\n(Запрет физической отрисовки говорящего)"]
        FRAME -->|"Портрет / экран"| POL3["DEPICTED_MEDIUM / OVER_SHOULDER\n(Отрисовка строго внутри носителя)"]
        FRAME -->|"Галлюцинация / память"| POL4["SILHOUETTE_WITHOUT_IDENTITY / EMPTY_LOCATION"]
    end

    subgraph DetailerLayer["4. Qwen Detailer с Fail-Closed Валидацией (detailer.py)"]
        FRAME --> QWEN{"QwenVisualDetailer\n(Structured Outputs + Semantic Safety)"}
        QWEN -->|"Валидно"| DET["Refined Shot Composition & Lighting\n(qwen_detailed = true)"]
        QWEN -->|"Ошибка схемы / Неизвестный enum / Выдуманное имя / Запретное действие"| FALL["Детерминированный fallback план\n(qwen_detailed = false, diagnostics recorded)"]
    end

    PLAN["Итоговый VisualEventPlan"]
    DET --> PLAN
    FALL --> PLAN
```

---

## 3. Реализованные доработки и компоненты

### 3.1. Structured Outputs и строгая Fail-Closed валидация ответа Qwen
- Передана явная JSON Schema (`SHOT_JSON_SCHEMA`) в `response_format` для OpenAI-compatible провайдеров и строгая локальная fail-closed валидация:
  1. **Точная схема полей:** обязательны ровно требуемые поля (`selected_id`, `event_id`, `shot_type`, `camera_angle`, `composition_focus`, `mood_and_atmosphere`).
  2. **Запрет лишних полей:** при наличии неизвестных ключей кадр отклоняется.
  3. **Запрет неизвестных enum:** валидируются только разрешенные значения `VisualShotType` и `CameraAngle`.
  4. **Совпадение идентификаторов:** проверка точного соответствия `selected_id` и `event_id`.

### 3.2. Усиленная семантическая валидация
- **Универсальный запрет антропонимов:** отклоняются любые новые имена и фамилии любого вида (не только специфические окончания), если слово отсутствует в сущностях `DocumentIR` и не входит в общеязыковой/кинематографический словарь. Проверено тестом на имя «Игорь».
- **Запрет местоименных физических действий:** для кадров с `non_physical_entity_ids` и безопасных политик запрещены конструкции вида «он/она/они стоит, идёт, смотрит, сидит, подходит, в центре...». Проверено тестом на фразе «Он стоит в центре комнаты».
- **Детерминизм описания действия:** `visual_action_description` сохраняется детерминированно из `EventIR`. Qwen управляет исключительно композицией, ракурсом, светом и атмосферой.

### 3.3. Реальный Qwen-адаптер (`V3QwenVisualDetailer`)
- Класс `V3QwenVisualDetailer` поддерживает HTTP-вызовы (OpenAI-compatible эндпоинты и Ollama API) с JSON-схемой и минимальным temperature.
- Ведется точный учет токенов (`prompt_tokens`, `completion_tokens`, `total_tokens`, `calls`).
- Предусмотрена фабрика `V3QwenVisualDetailer.from_settings(settings)` с бесшовной интеграцией в `StoryAnalyzerV3Pipeline.from_settings(settings)`.

### 3.4. Расширенный набор тестов (20 тестов)
В [`tests/test_v3_event_planner.py`](file:///C:/Users/Administrator/Documents/Codex/2026-09-16/image-generator-mvp/outputs/ImageGenerator/tests/test_v3_event_planner.py) добавлены негативные и интеграционные сценарии:
- `test_qwen_detailer_fail_closed_on_unknown_enum` — отказ при неизвестном значении enum.
- `test_qwen_detailer_fail_closed_on_missing_field` — отказ при пропущенном поле схемы.
- `test_qwen_detailer_fail_closed_on_extra_fields` — отказ при наличии лишних ключей.
- `test_qwen_detailer_fail_closed_on_invented_character_name` — отказ при выдуманном персонаже в описании.
- `test_qwen_detailer_fail_closed_on_invented_first_name_igor` — отказ при выдуманном имени «Игорь» без фамильных окончаний.
- `test_qwen_detailer_fail_closed_on_pronoun_physical_action_for_voice_entity` — отказ при фразе «Он стоит в центре комнаты» для голосовой сущности.
- `test_qwen_detailer_fail_closed_on_non_physical_entity_in_physical_action` — отказ при физической активности голосовой сущности.
- `test_v3_qwen_detailer_from_settings_factory` — корректная инициализация из настроек.

---

## 4. Пример сериализованного VisualEventPlan

Ниже приведен реальный сериализованный JSON-вывод планировщика на тестовом примере со смешанной модальностью (физический герой + голос по рации):

```json
{
  "plan_id": "plan_a4c4852ab8a9_1727821055",
  "story_hash": "a4c4852ab8a97a5036f03ee71ad78e25757a933b2ca0f373a4a4dd8a5c1d3d05",
  "doc_mode": "narrative",
  "target_budget": 3,
  "selected_events": [
    {
      "selected_id": "sel_0",
      "event_id": "ev_0",
      "event_index": 0,
      "section_id": "sec_0",
      "span": {
        "start": 0,
        "end": 30,
        "text": "Алексей вошел в диспетчерскую."
      },
      "framing_policy": "PHYSICAL_ACTOR",
      "shot_type": "establishing_wide",
      "camera_angle": "eye_level",
      "primary_subject_entity_ids": [
        "ent_0"
      ],
      "secondary_entity_ids": [],
      "non_physical_entity_ids": [],
      "safe_framing_description": "Direct visual staging of confirmed physical actors: ['Алексей'].",
      "visual_action_description": "Visual enactment of: Алексей вошел в диспетчерскую.",
      "mood_and_atmosphere": "Narrative realism",
      "composition_focus": "Алексей",
      "source_fact_ids": [
        "fact_ev_0_0"
      ],
      "selection_reason_codes": [
        "EXPOSITION_ESTABLISHING"
      ],
      "selection_rationale": "Opening scene / narrative exposition",
      "qwen_detailed": false,
      "qwen_diagnostics": null
    },
    {
      "selected_id": "sel_1",
      "event_id": "ev_2",
      "event_index": 2,
      "section_id": "sec_0",
      "span": {
        "start": 56,
        "end": 117,
        "text": "По рации раздался голос Виктора: «Алексей, заблокируй шлюз!»."
      },
      "framing_policy": "REACTION_OF_CONFIRMED_CHARACTER",
      "shot_type": "reaction_shot",
      "camera_angle": "eye_level",
      "primary_subject_entity_ids": [
        "ent_0"
      ],
      "secondary_entity_ids": [],
      "non_physical_entity_ids": [
        "ent_1"
      ],
      "safe_framing_description": "Frame confirmed physical character ['Алексей'] listening/reacting. Voice interlocutor ['Виктор'] is off-screen/audio-only.",
      "visual_action_description": "Visual enactment of: По рации раздался голос Виктора: «Алексей, заблокируй шлюз!».",
      "mood_and_atmosphere": "Dramatic / cinematic",
      "composition_focus": "Reaction of Алексей",
      "source_fact_ids": [
        "fact_ev_2_0"
      ],
      "selection_reason_codes": [
        "CLIMAX_BEAT"
      ],
      "selection_rationale": "Critical narrative dramatic peak / action climax",
      "qwen_detailed": false,
      "qwen_diagnostics": null
    },
    {
      "selected_id": "sel_2",
      "event_id": "ev_3",
      "event_index": 3,
      "section_id": "sec_0",
      "span": {
        "start": 118,
        "end": 146,
        "text": "Алексей закрыл тяжелый шлюз."
      },
      "framing_policy": "PHYSICAL_ACTOR",
      "shot_type": "medium_action",
      "camera_angle": "eye_level",
      "primary_subject_entity_ids": [
        "ent_0"
      ],
      "secondary_entity_ids": [],
      "non_physical_entity_ids": [],
      "safe_framing_description": "Direct visual staging of confirmed physical actors: ['Алексей'].",
      "visual_action_description": "Visual enactment of: Алексей закрыл тяжелый шлюз.",
      "mood_and_atmosphere": "Narrative realism",
      "composition_focus": "Алексей",
      "source_fact_ids": [
        "fact_ev_3_0"
      ],
      "selection_reason_codes": [
        "RESOLUTION_BEAT"
      ],
      "selection_rationale": "Story climax / narrative resolution",
      "qwen_detailed": false,
      "qwen_diagnostics": null
    }
  ],
  "actor_coverage": {
    "ent_0": 3
  },
  "metadata": {
    "planning_sec": 0.001,
    "target_budget": 3,
    "total_candidate_events": 4,
    "selected_count": 3,
    "graph_nodes_count": 4,
    "graph_edges_count": 4,
    "primary_actors_count": 1,
    "qwen_detailed_count": 0
  },
  "provenance": {
    "generator": "StoryAnalyzerV3.VisualEventPlanner",
    "stage": "Stage 6: Visual Event Planner",
    "schema_version": "3.0",
    "story_hash": "a4c4852ab8a97a5036f03ee71ad78e25757a933b2ca0f373a4a4dd8a5c1d3d05"
  }
}
```

---

## 5. Протоколы тестирования

### 5.1. Stage 6 Тесты (`tests/test_v3_event_planner.py`)
```
test_budget_constraints_and_chronological_ordering ... ok
test_causal_and_dialogue_edges_in_graph ... ok
test_depicted_portrait_safe_framing ... ok
test_deterministic_fallback_without_qwen ... ok
test_key_character_coverage ... ok
test_perceived_voice_safe_framing ... ok
test_qwen_detailer_fail_closed_on_extra_fields ... ok
test_qwen_detailer_fail_closed_on_id_mismatch ... ok
test_qwen_detailer_fail_closed_on_invented_character_name ... ok
test_qwen_detailer_fail_closed_on_invented_first_name_igor ... ok
test_qwen_detailer_fail_closed_on_missing_field ... ok
test_qwen_detailer_fail_closed_on_non_physical_entity_in_physical_action ... ok
test_qwen_detailer_fail_closed_on_pronoun_physical_action_for_voice_entity ... ok
test_qwen_detailer_fail_closed_on_unknown_enum ... ok
test_qwen_detailer_successful_refinement ... ok
test_review_and_factual_document_mode_quotas ... ok
test_v3_qwen_detailer_from_settings_factory ... ok
test_visual_event_plan_json_round_trip ... ok
test_voice_only_entity_safe_framing ... ok
test_zero_hallucinated_events_and_spans ... ok

Ran 20 tests in 0.491s
OK
```

### 5.2. V3 Regression Suite (99/99 PASS)
```powershell
.\.venv\Scripts\python.exe tests/run_v3_test_system.py regression
# Ran 99 tests in 2.672s. OK
```

### 5.3. Critical Contracts (7/7 PASS)
```powershell
.\.venv\Scripts\python.exe tests/run_v3_test_system.py critical
# Ran 7 tests in 0.405s. OK
```

### 5.4. Полный набор тестов репозитория (648/648 PASS)
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
# Ran 648 tests in 207.468s. OK
```

### 5.5. Проверка контрольной суммы SQLite
```powershell
Get-FileHash data/app.sqlite -Algorithm SHA256

Algorithm       Hash                                                              Path
---------       ----                                                              ----
SHA256          A6AB470331D33868C97B9BAA1D7A33F89EC2A5248F2704BDB5CFF6EC08EE62F1 C:\Users\Administrator\...
```

---

## 6. Заключение

Этап 6 полностью доработан, усилен семантическими проверками и закрыт:
1. `VisualEventPlan` построен как строго типизированный, полностью трассируемый план кадров поверх неизменяемого `DocumentIR`.
2. Правила безопасности кадрирования и семантическая валидация текста исключают появление фантомных и непоказываемых сущностей (включая имена типа «Игорь» и местоименные действия «Он стоит в центре комнаты»).
3. Реализована поддержка Structured Outputs (JSON Schema), строгая fail-closed валидация схемы и адаптер Qwen с учетом токенов.
4. Отсутствуют регрессии (648/648 тестов успешно пройдены).
