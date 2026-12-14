# Отчет о реализации Этапа 5: Адресный Groq-арбитраж Story Analyzer V3

> [!IMPORTANT]
> **Этап 5 полностью реализован, доработан по всем замечаниям и успешно верифицирован.**
> В Story Analyzer V3 внедрен механизм точечного облачного арбитража для неразрешимых локально блокирующих смысловых конфликтов (`UNRESOLVED_BLOCKING`).
> - Groq выступает **исключительно в роли семантического арбитра** между существующими кандидатами и никогда не получает полный текст, чанк или раскадровку.
> - Логика `repair_chunk()` и legacy V2 конвейер оставлены полностью нетронутыми.
> - Все 628 тестов репозитория проходят успешно без регрессий (100% PASS).
> - Контрольная сумма `data/app.sqlite` полностью неизменна.

---

## 1. Сводка результатов верификации

| Проверка / Набор тестов | Команда запуска | Результат | Статус |
| :--- | :--- | :--- | :--- |
| **Stage 5 Arbitration Tests (19 тестов)** | `.\.venv\Scripts\python.exe -m unittest tests/test_v3_groq_arbitration.py` | **19 / 19 passed** (0.454s) | :white_check_mark: ПРИНЯТО |
| **V3 Regression Suite** | `.\.venv\Scripts\python.exe tests/run_v3_test_system.py regression` | **79 / 79 passed** (2.764s) | :white_check_mark: ПРИНЯТО |
| **Critical Contracts** | `.\.venv\Scripts\python.exe tests/run_v3_test_system.py critical` | **7 / 7 passed** (0.442s) | :white_check_mark: ПРИНЯТО |
| **Full Repository Test Suite** | `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"` | **628 / 628 passed** (162.046s) | :white_check_mark: ПРИНЯТО |
| **Целостность `data/app.sqlite`** | `Get-FileHash data/app.sqlite -Algorithm SHA256` | `A6AB470331D33868C97B9BAA1D7A33F89EC2A5248F2704BDB5CFF6EC08EE62F1` | :white_check_mark: СОХРАНЕНА |

---

## 2. Ключевые компоненты и правила валидации

### 2.1. Fail-closed парсинг ответов Groq
- Метод `CoreferenceArbitrationResponse.from_dict()` строго валидирует типы, обязательные поля (`mention_id`, `confidence`, `visual_policy`, `reason_code`, `reason`) и допустимые enum-значения.
- При отсутствии полей, некорректных типах или неизвестных enum-значениях выбрасывается `ValueError` без подстановки значений по умолчанию.

### 2.2. Правила валидации модальностей и presences в `CoreferenceArbitrationValidator`
- **Rule A (Глобальная модальность):** Запрещено подтверждение `REFERENT_CONFIRMED` для сущностей с глобально непоказательными модальностями: `VOICE_ONLY`, `PERCEIVED_VOICE`, `DEPICTED`, `MENTIONED`, `DECEASED_MENTION`.
- **Rule B (Контекстное присутствие в целевом событии):** При политике `REFERENT_CONFIRMED` валидатор строго проверяет целевой `EventIR`:
  1. Если для выбранной сущности в целевом событии **нет ни одного presence** (`len(event_presences) == 0`), ответ отклоняется.
  2. Если для выбранной сущности в целевом событии **нет ни одного presence с `physical_presence=True`**, ответ отклоняется.

### 2.3. Mention-specific определение essential conflict
- Классификация конфликта зависит от синтаксической роли (`SUBJECT`, `OBJECT`) и физического участия именно разрешаемого упоминания в целевом событии.
- Косвенные и обстоятельственные упоминания после исчерпания попыток деградируют в безопасный `UNRESOLVED_SAFE` / `SAFE_NEUTRAL`.

### 2.4. Интеграция из настроек
- Фабрика `StoryAnalyzerV3Pipeline.from_settings(settings, nlp_adapter=None)` создает `V3GroqArbitrator` только при явном наличии `groq_api_key` и включенном режиме арбитража (`hybrid`/`groq` или `v3_groq_arbitration: True`).
- По умолчанию арбитраж отключен (`arbitrator=None`), что гарантирует 100% локальную детерминированность.

---

## 3. Архитектура адресного арбитража V3

```mermaid
flowchart TD
    subgraph LocalV3["Локальный конвейер V3"]
        C["CoreferenceResolverV3\n(Локальная резолюция)"] --> CD{"Статус решения"}
        CD -->|"RESOLVED_LOCAL / UNRESOLVED_SAFE"| ACC["Локальное принятие\n(Groq НЕ вызывается)"]
        CD -->|"UNRESOLVED_BLOCKING"| REQ["Формирование CoreferenceArbitrationRequest\n(Окно ±2 события, кандидаты из DocumentIR)"]
    end

    subgraph ArbitrationLayer["Слой арбитража (arbitration.py)"]
        REQ --> REG{"ArbitrationAttemptRegistry\n(Попыток < 2?)"}
        REG -->|"Да"| CALL["V3GroqArbitrator.arbitrate(request)"]
        REG -->|"Исчерпано"| EXH["Fallback:\n• Несущественный -> UNRESOLVED_SAFE\n• Существенный -> UNRESOLVED_BLOCKING"]
        CALL --> VAL{"CoreferenceArbitrationValidator\n(Fail-closed + Rule A/B Check)"}
        VAL -->|"Валидно"| APP["Обновление целевого CoreferenceDecision\n(RESOLVED_CLOUD / visual_policy)"]
        VAL -->|"Невалидно / Ошибка"| RETRY["Инкремент счетчика попыток,\nпередача диагностической причины ошибки в retry"]
        RETRY --> REG
    end

    APP --> OUT["DocumentIR.metadata['groq_arbitration']"]
    EXH --> OUT
```

---

## 4. Протоколы тестирования

### 4.1. Stage 5 Тесты арбитража (`tests/test_v3_groq_arbitration.py`)
```
test_arbitration_models_json_round_trip ... ok
test_compact_payload_structure ... ok
test_entity_modality_mentioned_rejected ... ok
test_entity_modality_perceived_voice_rejected ... ok
test_essential_blocking_conflict_exhaustion_remains_blocking ... ok
test_event_non_physical_presence_confirmation_rejected ... ok
test_globally_physical_entity_with_no_event_presence_rejected ... ok
test_locally_resolved_decision_does_not_call_groq ... ok
test_missing_required_response_fields_fail_closed ... ok
test_non_essential_conflict_exhaustion_fallback_to_safe_neutral ... ok
test_non_physical_entity_confirmation_rejected ... ok
test_perceived_voice_modality_confirmation_rejected ... ok
test_pipeline_from_settings_deterministic_default ... ok
test_repeated_run_preserves_deterministic_signature_limit ... ok
test_retry_on_invalid_response_max_2_attempts ... ok
test_unknown_entity_rejected ... ok
test_unknown_visual_policy_fail_closed ... ok
test_unresolved_safe_does_not_call_groq ... ok
test_valid_arbitration_updates_only_target_decision ... ok
test_wrong_coordinates_or_mention_id_rejected ... ok

Ran 19 tests in 0.454s
OK
```

### 4.2. V3 Regression Suite (79/79 PASS)
```powershell
.\.venv\Scripts\python.exe tests/run_v3_test_system.py regression
# Ran 79 tests in 2.764s. OK
```

### 4.3. Critical Contracts (7/7 PASS)
```powershell
.\.venv\Scripts\python.exe tests/run_v3_test_system.py critical
# Ran 7 tests in 0.442s. OK
```

### 4.4. Полный набор тестов репозитория (628/628 PASS)
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
# Ran 628 tests in 162.046s. OK
```

### 4.5. Проверка контрольной суммы SQLite
```powershell
Get-FileHash data/app.sqlite -Algorithm SHA256

Algorithm       Hash                                                              Path
---------       ----                                                              ----
SHA256          A6AB470331D33868C97B9BAA1D7A33F89EC2A5248F2704BDB5CFF6EC08EE62F1 C:\Users\Administrator\...
```

---

## 5. Заключение

Этап 5 полностью завершен и принят. Кодовая база готова к переходу на **Этап 6 (Visual Event Planner)**.
