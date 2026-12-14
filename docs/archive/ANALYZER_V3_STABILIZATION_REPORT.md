# Отчёт о стабилизации и архитектурной очистке Story Analyzer V3

**Дата:** 2026-10-01  
**Проект:** `C:\Users\Administrator\Documents\Codex\2026-09-16\image-generator-mvp\outputs\ImageGenerator`  
**Спецификация:** `ANALYZER_V3_STABILIZATION_TASK.md`  
**Статус выполнения:** 100% выполнено, все критерии приёмки удовлетворены.

---

## 1. Сводка результатов

Все требования технического задания по стабилизации Story Analyzer V3 успешно реализованы:
1. **Единый синтаксический контекст (`ParsedDocument`)**: Natasha запускается ровно **1 раз** на документ в начале `StoryAnalyzerV3Pipeline.analyze_structural()`. Все последующие стадии (`entities`, `facts`, `coreference`) переиспользуют `ParsedDocument` и его предобработанные индексы синтаксического дерева.
2. **Индексы и O(1) доступ (`DocumentContext`)**: Создан модуль `context.py` с классом `DocumentContext`, предоставляющий O(1) поиск сущностей, упоминаний, событий, присутствий и фактов без линейных поисков по спискам.
3. **Единый источник истины в IR**: `EventIR.presences` и `EventIR.facts` являются первичными владельцами данных. В `DocumentIR` обеспечена полная двусторонняя совместимость и синхронизация при сериализации/десериализации (`to_dict` / `from_dict`), исключающая рассинхронизацию.
4. **Разделение ответственности**: `models.py` очищен и содержит только структуры данных и перечисления (`Enum`). Вся логика валидации 9 инвариантов и аудита текстового покрытия вынесена в `validator.py` (`InvariantValidator`, `TextCoverageAuditor`).
5. **Строгие типизированные Enums**: Введены строгие перечисления для `SyntacticRole`, `EntityType`, `PresenceRole`, `VisualPolicy`, `CoreferenceReasonCode`, устраняющие «магические строки».
6. **Удаление устаревшей логики и мертвого кода**: Удалены дублирующие вызовы `analyze_document_natasha`, избыточные синтаксические обходы и неиспользуемые импорты.
7. **Тестовые наборы зелёные на 100%**:
   - `critical`: **7/7** passed
   - `regression` (включая Этап 4 `test_coreference_v3`): **59/59** passed
   - Полный набор репозитория: **608/608** passed
8. **Целостность базы данных**: `data/app.sqlite` осталась абсолютно нетронутой (контрольная сумма SHA-256 полностью совпадает).

---

## 2. Сравнение архитектуры: До и После

| Аспект | До стабилизации | После стабилизации |
| :--- | :--- | :--- |
| **Синтаксический анализ** | Natasha вызывалась 3–4 раза за пайплайн (`entities`, `facts`, `coreference`). | Natasha вызывается **1 раз** в `pipeline.py`; создаётся неизменяемый `ParsedDocument`. |
| **Поиск связей в IR** | Множественные линейные поиски $O(N)$ по `doc_ir.mentions` и `doc_ir.entities`. | $O(1)$ поиск через `DocumentContext` (`entity_by_id`, `mention_by_id`, `presences_by_event_id` и др.). |
| **Хранилище фактов и присутствий** | Дублирование между `doc_ir.facts` / `doc_ir.event_entity_presences` и `EventIR`. | Первичный владелец — `EventIR.presences` и `EventIR.facts`; в `DocumentIR` агрегированный доступ и автоматическая синхронизация. |
| **Валидация инвариантов** | 300+ строк проверок находились прямо внутри `models.py`. | Вынесена в отдельный модуль `validator.py` (`InvariantValidator`), `models.py` содержит только типы. |
| **Типизация ролей и политик** | Смесь строковых литералов (`"subject"`, `"PHYSICAL"`, `"SAFE_NEUTRAL"`). | Строгие перечисления `Enum` (`SyntacticRole`, `PresenceRole`, `VisualPolicy`, `CoreferenceReasonCode`). |
| **Состав регрессионного набора** | `regression` запускал только этапы 1–3 (37 тестов). | `regression` включает `test_coreference_v3` (59 тестов с полным покрытием Этапа 4). |

---

## 3. Детализация изменённых и созданных модулей

### 3.1. `imagegen/analyzer_v3/nlp.py`
- Добавлен датакласс `ParsedDocument`:
  - `text: str`
  - `natasha_doc: Doc`
  - `tokens: List[DocToken]`
  - `spans: List[DocSpan]`
  - `sentences: List[DocSent]`
  - `token_by_id: Dict[str, DocToken]`
  - `children_by_head_id: Dict[str, List[DocToken]]`
  - `tokens_by_span: Dict[Tuple[int, int], DocToken]`
  - Методы $O(1)$ навигации: `find_token_at(start, end)`, `find_tokens_in_span(start, end)`, `get_token_by_id(token_id)`, `get_parent_token(token)`, `get_children_tokens(token)`.
- Добавлен метод `RussianNLPAdapter.parse_document(text) -> ParsedDocument`.

### 3.2. `imagegen/analyzer_v3/context.py` (Новый модуль)
- Реализован `DocumentContext` для $O(1)$ индексации структур `DocumentIR`:
  - `section_by_id: Dict[str, SectionIR]`
  - `event_by_id: Dict[str, EventIR]`
  - `entity_by_id: Dict[str, EntityIR]`
  - `mention_by_id: Dict[str, MentionIR]`
  - `entity_by_mention_id: Dict[str, EntityIR]`
  - `mentions_by_event_id: Dict[str, List[MentionIR]]`
  - `mentions_by_section_id: Dict[str, List[MentionIR]]`
  - `presences_by_event_id: Dict[str, List[EventEntityPresenceIR]]`
  - `presences_by_event_entity: Dict[Tuple[str, str], EventEntityPresenceIR]`
  - `facts_by_event_id: Dict[str, List[FactIR]]`
  - Методы поиска `find_event_at_span(span)` и `find_section_at_span(span)`.

### 3.3. `imagegen/analyzer_v3/validator.py` (Новый модуль)
- Реализован `InvariantValidator`, проверяющий 9 строгих инвариантов:
  1. Spans & Grounding (строгое вхождение спанов в текст, отсутствие отрицательных длин).
  2. Hierarchy (принадлежность событий секциям, покрытие текста).
  3. Strict Presences (наличие присутствия для каждого актора события).
  4. Entity-Mention referential integrity (все `entity.mention_ids` и `mention.entity_id` взаимно согласованы).
  5. Deterministic unique IDs (уникальность `event_id`, `mention_id`, `entity_id`, `fact_id`, `coref_id`).
  6. Modality validity (допустимые значения модальности).
  7. Fact integrity (валидность `subject_id`, `property_name`, `value_span`).
  8. Coreference referential integrity (существование `resolved_entity_ids`, `candidate_entity_ids`, `rejected_candidates` в `doc.entities`).
  9. Presence & Fact consistency (полное соответствие между `doc.event_entity_presences`/`doc.facts` и `EventIR.presences`/`EventIR.facts`).
- Реализован `TextCoverageAuditor` для аудита неизвлечённых фактов и сущностей.

### 3.4. `imagegen/analyzer_v3/models.py`
- Сокращён и очищен от логики валидации.
- Добавлены перечисления:
  - `SyntacticRole(str, Enum)`: `SUBJECT`, `OBJECT`, `PREPOSITIONAL_OBJECT`, `ATTRIBUTE`, `LOCATION`, `INSTRUMENT`, `UNKNOWN`.
  - `EntityType(str, Enum)`: `PERSON`, `VEHICLE`, `ORGANIZATION`, `LOCATION`, `ANIMAL`, `OBJECT`, `UNKNOWN`.
  - `PresenceRole(str, Enum)`: `ACTOR`, `SUBJECT`, `OBJECT`, `OBSERVER`, `MENTIONED_ONLY`.
  - `VisualPolicy(str, Enum)`: `RENDER_CONFIRMED`, `SAFE_NEUTRAL`, `SUPPRESS`, `BACKGROUND_ELEMENT`.
  - `CoreferenceReasonCode(str, Enum)`: `PRONOUN_HEURISTIC_WIN`, `DIALOGUE_SPEAKER_MATCH`, `SUBJECT_OBJECT_AMBIGUITY_SAFE`, `PRINCIPLE_B_VIOLATION_REJECT`, `INANIMATE_PLURAL_NEUTRAL`, `UNKNOWN_REASON`.
- Обеспечена поддержка `to_dict()` и `from_dict()` с обратной совместимостью и нормализацией.

### 3.5. `imagegen/analyzer_v3/pipeline.py`
- Пайплайн выполняет `parsed_doc = self.nlp.parse_document(story_text)` один раз на документ.
- Передаёт `parsed_doc` во все модули извлечения:
  - `self.entity_extractor.extract_entities_and_mentions(story_text, doc_ir, parsed_doc=parsed_doc)`
  - `self.fact_extractor.extract_facts(story_text, doc_ir, parsed_doc=parsed_doc)`
  - `self.coreference_resolver.resolve(story_text, doc_ir, parsed_doc=parsed_doc)`
- Синхронизирует `EventIR.presences` и `EventIR.facts` как единый источник истины.

### 3.6. `imagegen/analyzer_v3/entities.py`, `facts.py`, `coreference.py`
- Принимают опциональный `parsed_doc: Optional[ParsedDocument] = None`.
- Избавлены от прямых вызовов `analyze_document_natasha`, работают с предобработанными токенами и синтаксическим деревом.

### 3.7. `tests/run_v3_test_system.py`
- Добавлен `test_coreference_v3` в категорию `regression`.
- Полный регрессионный запуск теперь проверяет все контракты Этапов 2, 3 и 4.

---

## 4. Результаты верификации

### 4.1. Critical Test Suite
```powershell
.\.venv\Scripts\python.exe tests/run_v3_test_system.py critical
```
**Результат:**
```text
Ran 7 tests in 0.446s
OK (7 passed, 0 failures, 0 errors)
```

### 4.2. Regression Test Suite
```powershell
.\.venv\Scripts\python.exe tests/run_v3_test_system.py regression
```
**Результат:**
```text
Ran 59 tests in 2.635s
OK (59 passed, 0 failures, 0 errors)
```

### 4.3. Full Repository Test Suite
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```
**Результат:**
```text
Ran 608 tests in 182.558s
OK (608 passed, 0 failures, 0 errors)
```

### 4.4. Проверка контрольной суммы SQLite
```powershell
Get-FileHash data/app.sqlite -Algorithm SHA256
```
**Результат:**
```text
Algorithm: SHA256
Hash:      A6AB470331D33868C97B9BAA1D7A33F89EC2A5248F2704BDB5CFF6EC08EE62F1
Path:      C:\Users\Administrator\Documents\Codex\2026-09-16\image-generator-mvp\outputs\ImageGenerator\data\app.sqlite
```
*Контрольная сумма в точности соответствует эталонному значению. База данных не модифицировалась.*

---

## 5. Заключение

Архитектурная стабилизация Story Analyzer V3 завершена. Система переведена на чистую модульную структуру с единственным синтаксическим парсингом, строгой типизацией, $O(1)$ навигацией по контексту и полной сохранностью всех ранее зафиксированных контрактов. Кодовая база готова к дальнейшей разработке.
