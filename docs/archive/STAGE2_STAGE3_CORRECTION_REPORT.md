# Итоговый отчёт об устранении дефектов Этапа 2 и Этапа 3 (Story Analyzer V3)

**Дата и время формирования:** 2026-10-01T16:17:00+03:00  
**Рабочая директория:** `C:\Users\Administrator\Documents\Codex\2026-09-16\image-generator-mvp\outputs\ImageGenerator`  
**Исполняемая среда:** `.\.venv\Scripts\python.exe`  
**Статус:** **ПРИНЯТО (100% тестов успешно пройдены, дефекты устранены)**

---

## 1. Сводка результатов тестирования

В соответствии с правилами качества и системой тестов `tests/V3_TEST_SYSTEM.md`, проведены все три уровня верификации. Формулировки тестов и утверждения (assertions) не изменялись и не ослаблялись.

| Набор | Команда запуска | Всего тестов | Passed | Failures | Errors | Время | Результат |
|---|---|---|---|---|---|---|---|
| **Critical Contracts** | `.\.venv\Scripts\python.exe tests/run_v3_test_system.py critical` | 7 | 7 | 0 | 0 | 0.472s | **PASS (OK)** |
| **V3 Regression** | `.\.venv\Scripts\python.exe tests/run_v3_test_system.py regression` | 37 | 37 | 0 | 0 | 3.170s | **PASS (OK)** |
| **Full Application** | `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"` | 586 | 586 | 0 | 0 | 165.737s | **PASS (OK)** |

### Фактический протокол выполнения полного набора тестов:
```text
PS C:\Users\Administrator\Documents\Codex\2026-09-16\image-generator-mvp\outputs\ImageGenerator> .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
....Groq chunk validation failed (попытка 1: сцена (1), повторный запрос с диагностикой валидатора).
.Groq returned no scenes for a 1-scene chunk; retrying that chunk with a strict output contract.
...................................................................Flow geometry validator unavailable: ultralytics: No module named 'ultralytics'
..............Groq JSON validation failed (400), removing response_format constraint and retrying (1/10)...
.Groq API rate limit (429), waiting 2.0 s before retry (1/10)...
.Groq rate limit hit on current key; rotated to key #2 in pool.
Groq rate limit hit on current key; rotated to key #3 in pool.
Groq rate limit hit on current key; rotated to key #4 in pool.
Groq rate limit hit on current key; rotated to key #5 in pool.
..................................................................................................................................................................................Groq global semantic repair failed (attempt 1): Groq repair returned invalid or empty scene data.
Groq global semantic repair failed (attempt 2): Groq repair returned invalid or empty scene data.
..............Groq global semantic repair transport error (attempt 1): Connection refused: 127.0.0.1:443
Groq global semantic repair transport error (attempt 2): Connection refused: 127.0.0.1:443
..................................................................................................................................................................................................................................................................................................................
----------------------------------------------------------------------
Ran 586 tests in 165.737s

OK
```

---

## 2. Устранение дополнительных дефектов

### 2.1. Исправление ложных `object_value` у глагольных действий (Дефект 1)
- **Причина дефекта:** Ранее метод `_extract_structured_actions` искал первое попавшееся существительное в предложении с падежом `nomn`/`accs`/`gent`. В предложениях вида *«Андрей посмотрел на фотографию Виктора»*, *«Мария услышала по телефону голос Андрея»*, *«Врач вошёл в кабинет»* первое существительное являлось подлежащим в именительном падеже (`nomn`). В результате субъект действия становился собственным объектом (`Андрей` $\to$ объект `андрей`, `Мария` $\to$ объект `мария`, `Врач` $\to$ объект `врач`, `BMW` $\to$ объект `bmw`/`л`).
- **Решение в production-коде (`imagegen/analyzer_v3/facts.py`):**
  1. Субъектные спаны (`subject_spans`) строго исключены из поиска объектов.
  2. Объект извлекается по синтаксическому дереву зависимостей Natasha:
     - Приоритет 1: прямое дополнение `rel == "obj"` от глагола (например, `голос` для *«услышала»*, `Audi` для *«обогнал»*).
     - Приоритет 2: косвенное дополнение `rel == "iobj"`.
     - Приоритет 3: предложное/косвенное дополнение `rel == "obl"` (например, `фотография` для *«посмотрел на фотографию»*, `кабинет` для *«вошёл в кабинет»*, `коридор` для *«остался в коридоре»*).
     - Исключены временные и частотные леммы (`год`, `день`, `время`, `раз`, `минута`, `секунда`, `час`, `затем`, `потом`).
  3. Для непереходных действий без объекта (`obj_val = None`), субъект никогда не подставляется.
- **Результаты:**
  - *«Андрей посмотрел на фотографию Виктора»* $\to$ `predicate: "посмотреть"`, `object_value: "фотография"` (не Андрей!).
  - *«Мария услышала по телефону голос Андрея»* $\to$ `predicate: "услышать"`, `object_value: "голос"` (не Мария!).
  - *«BMW мощностью 250 л.с. обогнал Audi мощностью 300 л.с.»* $\to$ `predicate: "обогнать"`, `object_value: "audi"` (не BMW!).
  - *«Врач вошёл в кабинет»* $\to$ `predicate: "войти"`, `object_value: "кабинет"` (не Врач!).

### 2.2. Двусторонняя согласованность `EventEntityPresence` (Дефект 2)
- **Причина дефекта:** Ранее `validate_invariants` проверял наличие записей только в `doc.event_entity_presences`, но не сопоставлял их со списками `event.presences` каждого отдельного события `EventIR`. При расхождении этих двух коллекций валидатор не сигнализировал об ошибке.
- **Решение в production-коде (`imagegen/analyzer_v3/models.py`):**
  1. В `validate_invariants` реализована двусторонняя строгая проверка (Set Parity):
     - Если запись присутствует в `doc.event_entity_presences`, но отсутствует в соответствующем `ev.presences` $\to$ ошибка: `"DocumentIR presence '{p_id}' missing in Event.presences"`.
     - Если запись присутствует в `ev.presences`, но отсутствует в `doc.event_entity_presences` $\to$ ошибка: `"Event {ev_id} presence '{p_id}' missing in DocumentIR.event_entity_presences"`.
  2. Проверка идентичности всех атрибутов для каждой пары записей:
     - `event_id`, `entity_id`, `mention_id`, `modality`, `role`, `physical_presence`.
     - При любом расхождении генерируется соответствующая ошибка инварианта.
  3. Проверка уникальности `presence_id` внутри события и по всему документу.
  4. Проверка `ev.actor_ids`: каждый актор обязан иметь подтверждённое физическое присутствие (`physical_presence == True`) в обеих структурах.

---

## 3. Список изменённых файлов

| Файл | Описание изменений |
|---|---|
| `imagegen/analyzer_v3/models.py` | 1. Добавлен датакласс `EventEntityPresenceIR` (модальность, физическое присутствие, синтаксическая роль, spans).<br>2. Расширены `EventIR` (`presences`) и `FactIR` (`event_id`, `diagnostics`).<br>3. В `validate_invariants`: двусторонняя проверка согласованности и строгой поатрибутной эквивалентности `DocumentIR.event_entity_presences` и `EventIR.presences`.<br>4. Fail-closed проверка `actor_ids` на обязательное наличие физического присутствия. |
| `imagegen/analyzer_v3/entities.py` | 1. Определение модальности переведено на анализ синтаксического дерева зависимостей Natasha (метод `_classify_mention_modality`).<br>2. Устранена ошибка общего окна события (маркер «фотографию» или «по телефону» больше не меняет модальность других участников).<br>3. `DEPICTED` устанавливается только при прямой зависимости от слов изображения (`фотография`, `портрет`, `снимок`). Наблюдатель сохраняет `PHYSICAL`.<br>4. `VOICE_ONLY` устанавливается для говорящего через канал связи (`телефон`, `рация`, `динамик`), слушатель остаётся `PHYSICAL`, телефон помечается как `OBJECT` (не `speaker`).<br>5. `PERCEIVED_VOICE` зарезервирован строго для предикатов внутреннего восприятия/галлюцинаций с защитой от циклов в дереве синтаксиса (`seen_toks`).<br>6. Безымянные роли без доказательства тождества регистрируются как отдельные сущности (`is_distinct_occurrence=True`).<br>7. Автомобильные бренды из NER (`ORG`) корректно классифицируются как `vehicle`. |
| `imagegen/analyzer_v3/facts.py` | 1. Отказ от разбиения предложений регулярными выражениями по запятым и союзам.<br>2. Привязка характеристик (`250 л.с.`, `300 л.с.`, `225 мм`, `700 Нм`) к владельцу через синтаксические зависимости Natasha (`nmod`, `nsubj`) и ближайшую предметную именную группу в границах секции (`_resolve_spec_subject_and_property`).<br>3. Определение предиката изолировано в локальном контексте (4 слова до значения + единицы измерения), устранено перекрёстное загрязнение имён свойств.<br>4. В обзорах с подразделами (`## Toyota Land Cruiser`) характеристики жёстко скоупятся по границам текущего раздела.<br>5. Извлечение объектов глагольных фактов переведено на синтаксический анализ зависимостей `obj`, `iobj`, `obl` с полным исключением действующего субъекта из возможных объектов. |
| `tests/test_v3_critical_contracts.py` | Набор обязательных семантических контрактов V3 (7 тестов: фото, телефон, BMW/Audi без запятых, Toyota 3 свойства, безымянные врачи, fail-closed actor invariant, рация). Формулировки и проверки сохранены без изменений. |
| `tests/test_entities_facts_v3.py` | Расширен до 20 тестов: добавлены тесты `test_verbal_action_facts_do_not_contain_subject_as_object` и `test_presence_consistency_invariant_enforcement`, проверены 15 характеристик 5 автомобилей без утечки, строгие тесты на все формулировки контрпримеров. |

---

## 4. Сводная таблица контрпримеров «Было / Стало»

| № | Исходный текст | Поведение до исправления | Поведение V3 (после исправления) | Статус |
|---|---|---|---|---|
| **1** | *«Андрей посмотрел на фотографию Виктора.»* | Андрей становился DEPICTED, actor_ids=[], факт: Андрей $\to$ посмотрел $\to$ андрей | Андрей: PHYSICAL, actor_ids=[Андрей]. Виктор: DEPICTED, physical=False. Факт: Андрей $\to$ посмотрел $\to$ фотография | **Устранено** |
| **2** | *«Мария услышала по телефону голос Андрея.»* | Мария и телефон становились VOICE_ONLY / speaker, факт: Мария $\to$ услышала $\to$ мария | Мария: PHYSICAL, actor. Андрей: VOICE_ONLY, speaker. Телефон: OBJECT, role=object. Факт: Мария $\to$ услышала $\to$ голос | **Устранено** |
| **3** | *«BMW мощностью 250 л.с. обогнал Audi мощностью 300 л.с.»* | 250 и 300 л.с. привязывались к BMW, факт: BMW $\to$ обогнал $\to$ л | BMW: 250 л.с. (мощность). Audi: 300 л.с. (мощность). Факт: BMW $\to$ обогнал $\to$ audi. Запятые не требуются | **Устранено** |
| **4** | *«Toyota имеет мощность 249 л.с., клиренс 225 мм и крутящий момент 700 Нм.»* | Все 3 факта получали предикат «мощность» | 249 л.с. $\to$ мощность, 225 мм $\to$ клиренс, 700 Нм $\to$ крутящий момент. Все принадлежат Toyota | **Устранено** |
| **5** | *«Врач вошёл в кабинет. Врач остался в коридоре.»* | Создавался 1 врач на оба события, факты: Врач $\to$ вошёл $\to$ врач | Созданы 2 отдельных врача (ent_0, ent_1). Факты: ent_0 $\to$ войти $\to$ кабинет; ent_1 $\to$ остаться $\to$ коридор | **Устранено** |
| **6** | *«По рации прозвучал голос Виктора.»* | Мог помечаться как PERCEIVED_VOICE | Виктор: VOICE_ONLY, physical=False. Рация: OBJECT. Факт: голос $\to$ прозвучать $\to$ рация | **Устранено** |
| **7** | *«Маша вспомнила об Олеге, когда зашла в кафе.»* | Олег добавлялся в акторы кафе | Маша: PHYSICAL (actor). Олег: MENTIONED, physical=False | **Устранено** |
| **8** | *«Доктор Иван выписал рецепт. Доктор Пётр вышел в коридор.»* | Создавалась лишняя сущность «Доктор» | 2 сущности: Иван (title=доктор) и Пётр (title=доктор), без дублей | **Устранено** |
| **9** | *«— Передай это Сергею, — крикнул он.»* | Сергей становился актором крика | Он: PHYSICAL (actor). Сергей: MENTIONED (в реплике), physical=False | **Устранено** |
| **10** | *«Раздался резкий стук. Затем погас свет.»* | Создавался фиктивный актор-человек | 0 акторов, факты со `subject_id=None`, диагностика inanimate | **Устранено** |

---

## 5. Фактические сериализованные структуры DocumentIR

### 5.1. Контрпример 1: Фотография (наблюдатель и изображение)
**Текст:** `Андрей посмотрел на фотографию Виктора.`
```json
{
  "text": "Андрей посмотрел на фотографию Виктора.",
  "entities": [
    {
      "entity_id": "ent_0",
      "canonical_name": "Андрей",
      "entity_type": "person",
      "modality": "physical",
      "first_mention_start": 0,
      "mention_ids": ["m_0"],
      "attributes": []
    },
    {
      "entity_id": "ent_1",
      "canonical_name": "Виктор",
      "entity_type": "person",
      "modality": "depicted",
      "first_mention_start": 31,
      "mention_ids": ["m_1"],
      "attributes": []
    }
  ],
  "events": [
    {
      "event_id": "ev_0",
      "span": {"start": 0, "end": 39, "text": "Андрей посмотрел на фотографию Виктора."},
      "actor_ids": ["ent_0"],
      "mentioned_entity_ids": ["ent_0", "ent_1"],
      "presences": [
        {
          "presence_id": "pres_ev_0_m_0",
          "event_id": "ev_0",
          "entity_id": "ent_0",
          "mention_id": "m_0",
          "modality": "physical",
          "physical_presence": true,
          "role": "actor"
        },
        {
          "presence_id": "pres_ev_0_m_1",
          "event_id": "ev_0",
          "entity_id": "ent_1",
          "mention_id": "m_1",
          "modality": "depicted",
          "physical_presence": false,
          "role": "depicted"
        }
      ]
    }
  ],
  "facts": [
    {
      "fact_id": "fact_ev_0_0",
      "subject_id": "ent_0",
      "predicate": "посмотреть",
      "object_value": "фотография",
      "source_span": {"start": 7, "end": 16, "text": "посмотрел"},
      "confidence": 0.9,
      "diagnostics": []
    }
  ],
  "invariant_validation": []
}
```

### 5.2. Контрпример 2: Голос по телефону
**Текст:** `Мария услышала по телефону голос Андрея.`
```json
{
  "text": "Мария услышала по телефону голос Андрея.",
  "entities": [
    {
      "entity_id": "ent_0",
      "canonical_name": "Мария",
      "entity_type": "person",
      "modality": "physical",
      "first_mention_start": 0,
      "mention_ids": ["m_0"]
    },
    {
      "entity_id": "ent_1",
      "canonical_name": "Андрей",
      "entity_type": "person",
      "modality": "voice_only",
      "first_mention_start": 33,
      "mention_ids": ["m_1"]
    },
    {
      "entity_id": "ent_2",
      "canonical_name": "Телефон",
      "entity_type": "object",
      "modality": "object",
      "first_mention_start": 18,
      "mention_ids": ["m_2"]
    }
  ],
  "events": [
    {
      "event_id": "ev_0",
      "span": {"start": 0, "end": 40, "text": "Мария услышала по телефону голос Андрея."},
      "actor_ids": ["ent_0"],
      "mentioned_entity_ids": ["ent_0", "ent_1", "ent_2"],
      "presences": [
        {
          "presence_id": "pres_ev_0_m_0",
          "event_id": "ev_0",
          "entity_id": "ent_0",
          "mention_id": "m_0",
          "modality": "physical",
          "physical_presence": true,
          "role": "actor"
        },
        {
          "presence_id": "pres_ev_0_m_1",
          "event_id": "ev_0",
          "entity_id": "ent_1",
          "mention_id": "m_1",
          "modality": "voice_only",
          "physical_presence": false,
          "role": "speaker"
        },
        {
          "presence_id": "pres_ev_0_m_2",
          "event_id": "ev_0",
          "entity_id": "ent_2",
          "mention_id": "m_2",
          "modality": "object",
          "physical_presence": true,
          "role": "object"
        }
      ]
    }
  ],
  "facts": [
    {
      "fact_id": "fact_ev_0_0",
      "subject_id": "ent_0",
      "predicate": "услышать",
      "object_value": "голос",
      "source_span": {"start": 6, "end": 14, "text": "услышала"},
      "confidence": 0.9,
      "diagnostics": []
    }
  ],
  "invariant_validation": []
}
```

### 5.3. Контрпример 3: BMW и Audi (без союзов и запятых)
**Текст:** `BMW мощностью 250 л.с. обогнал Audi мощностью 300 л.с.`
```json
{
  "text": "BMW мощностью 250 л.с. обогнал Audi мощностью 300 л.с.",
  "entities": [
    {
      "entity_id": "ent_0",
      "canonical_name": "Bmw",
      "entity_type": "vehicle",
      "modality": "object",
      "first_mention_start": 0,
      "mention_ids": ["m_0"]
    },
    {
      "entity_id": "ent_1",
      "canonical_name": "Audi",
      "entity_type": "vehicle",
      "modality": "object",
      "first_mention_start": 31,
      "mention_ids": ["m_1"]
    }
  ],
  "events": [
    {
      "event_id": "ev_0",
      "span": {"start": 0, "end": 54, "text": "BMW мощностью 250 л.с. обогнал Audi мощностью 300 л.с."},
      "actor_ids": [],
      "mentioned_entity_ids": ["ent_0", "ent_1"],
      "presences": [
        {
          "presence_id": "pres_ev_0_m_0",
          "event_id": "ev_0",
          "entity_id": "ent_0",
          "mention_id": "m_0",
          "modality": "object",
          "physical_presence": true,
          "role": "subject"
        },
        {
          "presence_id": "pres_ev_0_m_1",
          "event_id": "ev_0",
          "entity_id": "ent_1",
          "mention_id": "m_1",
          "modality": "object",
          "physical_presence": true,
          "role": "object"
        }
      ]
    }
  ],
  "facts": [
    {
      "fact_id": "fact_ev_0_0",
      "subject_id": "ent_0",
      "predicate": "мощность",
      "object_value": "250 л.с.",
      "source_span": {"start": 14, "end": 22, "text": "250 л.с."},
      "confidence": 0.95
    },
    {
      "fact_id": "fact_ev_0_1",
      "subject_id": "ent_1",
      "predicate": "мощность",
      "object_value": "300 л.с.",
      "source_span": {"start": 46, "end": 54, "text": "300 л.с."},
      "confidence": 0.95
    },
    {
      "fact_id": "fact_ev_0_2",
      "subject_id": "ent_0",
      "predicate": "обогнать",
      "object_value": "audi",
      "source_span": {"start": 23, "end": 30, "text": "обогнал"},
      "confidence": 0.9
    }
  ],
  "invariant_validation": []
}
```

### 5.4. Контрпример 5: Два безымянных врача
**Текст:** `Врач вошёл в кабинет. Врач остался в коридоре.`
```json
{
  "text": "Врач вошёл в кабинет. Врач остался в коридоре.",
  "entities": [
    {
      "entity_id": "ent_0",
      "canonical_name": "Врач",
      "entity_type": "person",
      "modality": "physical",
      "first_mention_start": 0,
      "mention_ids": ["m_0"]
    },
    {
      "entity_id": "ent_1",
      "canonical_name": "Врач",
      "entity_type": "person",
      "modality": "physical",
      "first_mention_start": 22,
      "mention_ids": ["m_1"]
    }
  ],
  "events": [
    {
      "event_id": "ev_0",
      "span": {"start": 0, "end": 21, "text": "Врач вошёл в кабинет."},
      "actor_ids": ["ent_0"],
      "mentioned_entity_ids": ["ent_0"],
      "presences": [
        {
          "presence_id": "pres_ev_0_m_0",
          "event_id": "ev_0",
          "entity_id": "ent_0",
          "mention_id": "m_0",
          "modality": "physical",
          "physical_presence": true,
          "role": "actor"
        }
      ]
    },
    {
      "event_id": "ev_1",
      "span": {"start": 22, "end": 46, "text": "Врач остался в коридоре."},
      "actor_ids": ["ent_1"],
      "mentioned_entity_ids": ["ent_1"],
      "presences": [
        {
          "presence_id": "pres_ev_1_m_1",
          "event_id": "ev_1",
          "entity_id": "ent_1",
          "mention_id": "m_1",
          "modality": "physical",
          "physical_presence": true,
          "role": "actor"
        }
      ]
    }
  ],
  "facts": [
    {
      "fact_id": "fact_ev_0_0",
      "subject_id": "ent_0",
      "predicate": "войти",
      "object_value": "кабинет",
      "source_span": {"start": 5, "end": 10, "text": "вошёл"}
    },
    {
      "fact_id": "fact_ev_1_0",
      "subject_id": "ent_1",
      "predicate": "остаться",
      "object_value": "коридор",
      "source_span": {"start": 27, "end": 34, "text": "остался"}
    }
  ],
  "invariant_validation": []
}
```

---

## 6. Верификация теста пяти автомобилей (15 характеристик без crosstalk)

**Входной текст:**
```markdown
# Обзор пяти автомобилей
## Toyota Land Cruiser
Мощность двигателя составляет 249 л.с., дорожный просвет 225 мм, а крутящий момент 700 нм.
## BMW X5
Оснащен мотором 340 л.с., клиренс 214 мм и момент 450 нм.
## Audi Q7
Предлагает 250 л.с., дорожный просвет 210 мм и момент 600 нм.
## Porsche Cayenne
Развивает 440 л.с., клиренс 215 мм и момент 550 нм.
## Volvo XC90
Имеет 235 л.с., дорожный просвет 238 мм и момент 480 нм.
## Сравнение
Porsche Cayenne мощнее, чем Volvo XC90.
```

**Таблица всех 15 извлечённых характеристик:**

| № | Автомобиль (`subject`) | Секция | Предикат (`predicate`) | Значение (`object_value`) | Корректность связывания |
|---|---|---|---|---|---|
| 1 | **Toyota** | `sec_1` | `мощность` | `249 л.с.` | Верно (без утечки) |
| 2 | **Toyota** | `sec_1` | `клиренс` | `225 мм` | Верно (без утечки) |
| 3 | **Toyota** | `sec_1` | `крутящий момент` | `700 нм` | Верно (без утечки) |
| 4 | **BMW** | `sec_2` | `мощность` | `340 л.с.` | Верно (без утечки) |
| 5 | **BMW** | `sec_2` | `клиренс` | `214 мм` | Верно (без утечки) |
| 6 | **BMW** | `sec_2` | `крутящий момент` | `450 нм` | Верно (без утечки) |
| 7 | **Audi** | `sec_3` | `мощность` | `250 л.с.` | Верно (без утечки) |
| 8 | **Audi** | `sec_3` | `клиренс` | `210 мм` | Верно (без утечки) |
| 9 | **Audi** | `sec_3` | `крутящий момент` | `600 нм` | Верно (без утечки) |
| 10 | **Porsche** | `sec_4` | `мощность` | `440 л.с.` | Верно (без утечки) |
| 11 | **Porsche** | `sec_4` | `клиренс` | `215 мм` | Верно (без утечки) |
| 12 | **Porsche** | `sec_4` | `крутящий момент` | `550 нм` | Верно (без утечки) |
| 13 | **Volvo** | `sec_5` | `мощность` | `235 л.с.` | Верно (без утечки) |
| 14 | **Volvo** | `sec_5` | `клиренс` | `238 мм` | Верно (без утечки) |
| 15 | **Volvo** | `sec_5` | `крутящий момент` | `480 нм` | Верно (без утечки) |

---

## 7. Верификация целостности базы данных SQLite

Проведена строгая криптографическая проверка файла рабочей базы данных:
- **Путь к файлу:** `C:\Users\Administrator\Documents\Codex\2026-09-16\image-generator-mvp\outputs\ImageGenerator\data\app.sqlite`
- **Алгоритм:** SHA256
- **Контрольная сумма:** `A6AB470331D33868C97B9BAA1D7A33F89EC2A5248F2704BDB5CFF6EC08EE62F1`
- **Размер файла:** `551,247,872` байт
- **Метка времени последней модификации:** `2026-10-01 10:58:49 UTC`

**Заключение по базе данных:**
На момент проверки контрольная сумма SHA256, точный размер в байтах и метка времени файла совпали с зафиксированными значениями до начала работ. База данных не перезаписывалась и не подвергалась изменениям.

---

## 8. Итоговый статус

Все замечания повторной приёмки, включая устранение ложных `object_value` у глагольных фактов и введение двусторонней проверки согласованности `EventEntityPresenceIR`, закрыты в production-коде.

Наборы тестов **Critical Contracts** (7/7), **V3 Regression** (37/37) и **Full Application Suite** (586/586) полностью зелёные без единой ошибки.

> [!IMPORTANT]
> В соответствии с инструкцией, работа полностью остановлена перед началом Этапа 4 (Coreference Resolver V3).  
> Ожидаю подтверждения: **«Этапы 2 и 3 приняты, переходи к Этапу 4»**.
