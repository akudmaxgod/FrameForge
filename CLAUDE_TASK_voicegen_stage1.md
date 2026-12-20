# Задание: шаг «Аудио» с озвучкой VoiceGen — этап 1

Прочитай `CLAUDE.md` в корне. Его правила обязательны, особенно эти:
- Не читай и не печатай `settings.json`, `.env`, `data/`. Ключи не попадают в логи, ответы API, тесты, коммиты и отчёты.
- Не запускай и не останавливай сервер пользователя на порту 8765. Для своих проверок поднимай отдельный сервер на 8766 с временной папкой `--data`.
- Не запускай `git reset`, `git checkout .` и массовую очистку. Не коммить, коммит сделает Claude после проверки.
- Делай только то, что описано здесь. Не переписывай соседний код «заодно».

## Цель

Между шагами «Подготовка» и «Монтаж» нужен новый шаг **«Аудио»**. Порядок шагов становится таким: «1 Подготовка (сцены) → 2 Аудио → 3 Монтаж».

В шаге «Аудио» пользователь может:
1. сгенерировать озвучку через VoiceGen API;
2. загрузить свой аудиофайл;
3. выбрать, какая дорожка пойдёт в монтаж.

Документация API лежит в `C:\Users\Administrator\Downloads\Telegram Desktop\VoiceGen_API_2026-11-14.md`, нужны разделы до «Многоязычный дубляж». Базовый адрес: `https://api.qw1voicegencore.pro`. Авторизация: заголовок `Authorization: Bearer <ключ>`.

На этом этапе **не делать**: диалог несколькими голосами, клонирование, дубляж, музыку, SFX, генерацию картинок. Их сделаем на следующих этапах, но код пиши так, чтобы их можно было добавить, не переписывая модуль.

## 1. Ключ VoiceGen

- Новое поле настроек `voicegen_api_key`. Храни его так же, как `deepseek_api_key`:
  - в `imagegen/service.py` в `settings()`, `save_settings()` и в списке строковых ключей около строки 506;
  - пустое значение при сохранении не затирает уже сохранённый ключ (как сделано для deepseek около строки 493);
  - запасной вариант — переменная окружения `VOICEGEN_API_KEY`.
- В `public_settings()` поле `voicegen_api_key` всегда отдаётся пустым. Отдельно добавь флаг `voicegen_key_configured`.
- В окне настроек `app.js` (рядом со строкой 3845, поле DeepSeek) добавь поле «VoiceGen API Key»: тип `password`, плейсхолдер «Ключ сохранён…», если ключ уже есть.

## 2. Модуль `imagegen/voicegen.py`

Только стандартная библиотека (`urllib.request`, `json`). Новых зависимостей не добавлять.

```python
class VoiceGenError(DomainError)   # человекочитаемое сообщение на русском, без ключа
class VoiceGenClient:
    def __init__(self, api_key, base_url=BASE_URL, opener=None)  # opener подменяется в тестах
    def me(self)                         # GET /api/v1/client/me
    def models(self)                     # GET /api/v1/client/models
    def presets(self)                    # GET /api/v1/client/generation-presets
    def templates(self)                  # GET /api/v1/client/templates
    def voices(self, source, query='', category='all', page=1, page_size=30)
        # source: 'elevenlabs' | 'cartesia' | 'custom' | 'favorite'
    def preview(self, voice_id, source)  # аудио-байты предпрослушки
    def set_favorite(self, voice_id, value)
    def create_task(self, payload)       # POST /api/v1/client/tasks
    def task(self, task_id)              # GET /api/v1/client/tasks/{id}
    def cancel(self, task_id)
    def download(self, task_id) -> bytes # /download, с перенаправлениями
    def download_url(self, url) -> bytes # для timestamps_url
```

Требования к модулю:
- Таймауты: 30 с для запросов, 300 с для скачивания.
- Коды ответа переводятся в понятные сообщения:
  - 401 — «Неверный ключ VoiceGen»;
  - 403 — «Нет активного пакета VoiceGen»;
  - 404, 409, 422 — текст `detail` или `error_message` из ответа;
  - 502 и 503 — «VoiceGen временно недоступен».
- Ключ никогда не входит в текст исключения или лог.
- При перенаправлении на **другой** хост заголовок `Authorization` не передаётся. Для образца посмотри `_SafeRedirect` в `imagegen/real_people.py`.

## 3. Задача озвучки в проекте: `imagegen/voice_generation.py`

Это сервисный слой над клиентом. Он хранит задачи в БД и забирает результат.

- Новая таблица `voice_jobs`, создаётся миграцией так же, как остальные таблицы в `imagegen/db.py` или где они создаются. Поля:
  `id, project_id, client_task_id, remote_task_id, state, text_chars, voice_id, voice_name, model_id, settings_json, asset_id, srt_path, duration_ms, error, created_at, updated_at`.
  - Состояния `state`: `queued`, `running`, `downloading`, `done`, `error`, `cancelled`.
- `client_task_id` — это UUID. Он создаётся **один раз** и сохраняется в БД **до** отправки запроса. Любой повтор отправляет тот же UUID, чтобы символы не списались дважды. Это главное требование этапа.
- Порядок работы:
  1. `start(project_id, text, options)` проверяет текст (не пустой, не длиннее 1 000 000 символов) и ключ, записывает задачу и запускает фоновый поток.
  2. Фоновый поток создаёт задачу в VoiceGen, опрашивает статус каждые 3 с, затем скачивает MP3 и SRT.
  3. MP3 сохраняется в проект через существующий `service.editing.import_audio_file(project_id, path, filename)` из `imagegen/editing.py:568`. Свою копию логики импорта не пиши.
  4. SRT кладётся рядом: `assets/<project_id>/<asset_id>.srt`.
- После перезапуска сервера задачи в состоянии `queued`, `running` или `downloading` подхватываются: опрос продолжается по `remote_task_id`. Если `remote_task_id` нет, задача отправляется заново с тем же `client_task_id`.
- Всегда передаются `include_timestamps: true`, `timestamps_granularity: "phrase"`, `result_format: "single"`.
- Выбранная дорожка проекта хранится в поле проекта или в отдельной записи `voice_selection`: в ней лежит `asset_id`.

## 4. API сервера (`imagegen/server.py`)

Все ответы — JSON без ключа.

| Метод | Путь | Что делает |
|---|---|---|
| GET | `/api/voicegen/account` | баланс: `free_generation_remaining_chars`, пакет и срок из `/me`, флаг `configured` |
| GET | `/api/voicegen/models` | модели |
| GET | `/api/voicegen/presets` | пресеты |
| GET | `/api/voicegen/templates` | шаблоны |
| GET | `/api/voicegen/voices?source=&query=&category=&page=` | голоса |
| GET | `/api/voicegen/voices/<id>/preview?source=` | аудио предпрослушки, кэшируется на диске в `root/cache/voicegen_previews` |
| PUT | `/api/voicegen/voices/<id>/favorite` | избранное |
| GET | `/api/projects/<id>/voice` | текст сценария по умолчанию, список дорожек проекта (сгенерированные и загруженные), выбранная дорожка, активные задачи |
| POST | `/api/projects/<id>/voice/jobs` | запуск генерации: `{text, voice_id, voice_source, model_id, speed, volume, settings_preset?, template_id?, chunk_size?, thread_count?}` |
| GET | `/api/projects/<id>/voice/jobs/<job>` | состояние и прогресс |
| POST | `/api/projects/<id>/voice/jobs/<job>/cancel` | отмена |
| POST | `/api/projects/<id>/voice/select` | `{asset_id}` — выбрать дорожку для монтажа |
| GET | `/api/projects/<id>/voice/<asset_id>/srt` | скачать SRT |

Текст по умолчанию берётся из того, что уже собирает текст озвучки: `imagegen/voice_source.py`, функция `narration_text(story)`.

Загрузка своего файла идёт через уже существующий `POST /api/projects/<id>/edit/audio` (`imagegen/static/audio-upload.mjs`). Новый маршрут не нужен.

## 5. Интерфейс: новый модуль `imagegen/static/voice-studio.mjs`

Шаг в `index.html` (строки 26–28): добавь `<button class="step" data-view="audio">` между «Подготовка» и «Монтаж». Перенумеруй шаги: 1 Подготовка, 2 Аудио, 3 Монтаж. Иконку возьми из `mirage-icons.svg` (подходящую или добавь `headphones`).

В `app.js` в `render()` (строка 721) добавь ветку `view==='audio'`. Она вызывает `mountVoiceStudio(main,{project,api,notice:showNotice,goMontage})`. При уходе с шага вызывается `dispose()`, по образцу `montageView`.

Внешний вид — в стиле `mirage-studio.css`. Цвета, радиусы и кнопки бери из существующих классов. Новые стили клади в `imagegen/static/voice-studio.css`.

**Левая панель (ширина около 360 px):**
1. Заголовок «Введите текст». Большое поле, по умолчанию в нём текст сценария. Кнопка «Импорт из истории» возвращает текст сценария. Пользователь может вставить любой другой текст, например перевод. Внизу счётчик символов.
2. «Голос»: карточка выбранного голоса (имя, пол, язык, кнопка ▶). По клику открывается выбор голоса:
   - вкладки «Избранное», «ElevenLabs», «Cartesia», «Опубликованные» (`category=shared`), «Мои клоны»;
   - поиск, ▶ прослушивание, ☆ избранное, постраничная подгрузка.
3. «Модель»: список из `/api/voicegen/models`, по умолчанию `default_model_id`.
4. «Пресет»: пусто, `standard`, `stable`, `expressive`, `fast`. Если пресет выбран, ручные скорость и громкость отключаются, как сказано в документации.
5. «Скорость» 60–150 % и «Громкость» 50–200 %, ползунки с числом.
6. «Шаблон»: список из `/templates`, необязательно.
7. «Дополнительно» (свёрнуто): размер чанка 250–5000 и число потоков (1 — `max_threads` из `/me`).
8. «Баланс»: «Осталось N символов · спишется M». M — длина текста. Если M больше N, кнопка запуска неактивна, подсказка: «Не хватает символов».
9. Кнопка «Сгенерировать аудио». Перед запуском окно подтверждения: «Будет списано M символов VoiceGen. Остаток после: N−M. Продолжить?» с кнопками «Озвучить» и «Отмена».
10. Во время генерации показываются прогресс (0–100 из API) и кнопка «Отменить». После готовности — строка «Аудио готово · Далее: Монтаж →».

**Правая часть:**
1. «Дорожки · N»: карточки всех озвучек проекта. На карточке:
   - название (голос или имя файла), волна (`<canvas>`, пики считаются через Web Audio API `decodeAudioData`), длительность;
   - голос и время создания;
   - ▶ проигрывание, ⬇ скачать MP3, ⬇ SRT, если он есть;
   - кружок-переключатель «в монтаж».
2. Подсказка справа сверху: «Нажмите на кружок, чтобы выбрать аудио для монтажа».
3. Блок «Свой голос»: зона перетаскивания и кнопка «Выбрать файл» (WAV, MP3, M4A, AAC). Используй `uploadAudio` из `audio-upload.mjs`. Подпись: «Запись должна совпадать с текстом истории слово в слово, иначе подгонка разойдётся».

**Переход в монтаж.** «Далее: Монтаж» и шаг «3 Монтаж» открывают монтаж. Если дорожка выбрана и она отличается от голосовой дорожки (`role:'voice'`) в монтаже, она подставляется туда так же, как это делает `picker.onchange` в `imagegen/static/montage-editor.mjs` около строки 700: `audio_tracks` с `role:'voice'`. Затем показывается существующий вопрос «Применить подгонку звука к кадрам сейчас?» (`audioPlaque(...).ask()`). Логику не дублируй: вынеси из `montage-editor.mjs` экспортируемую функцию, например `applyVoiceTrack(editor, {asset_id, duration_ms})`, и вызывай её из обоих мест.

Обязательно добавь `data-testid` на основные элементы: `voice-text`, `voice-picker`, `voice-generate`, `voice-confirm`, `voice-track`, `voice-track-select`, `voice-upload`, `voice-balance`.

Кэш: обнови `?v=` у изменённых модулей в `index.html` и в импортах.

## 6. Тесты

Python, файл `tests/test_voicegen.py`. Только подставной HTTP: `opener`-заглушка или локальный `http.server` на свободном порту. **Никаких настоящих запросов к VoiceGen.**
- Клиент: правильные пути и заголовок `Authorization`; коды 401, 403 и 503 дают понятные сообщения без ключа в тексте; на чужой хост при перенаправлении `Authorization` не уходит.
- Повтор: если первая отправка оборвалась, вторая идёт с **тем же** `client_task_id`.
- Полный цикл: `queued → running → done`, скачаны MP3 (подложи короткий настоящий MP3 или WAV, созданный через `av` в тесте) и SRT; создан asset; `voice_jobs.state='done'`.
- Ошибка API даёт `state='error'` и текст ошибки.
- Подхват после перезапуска: задача в `running` с `remote_task_id` доводится до конца.
- `public_settings` не отдаёт ключ, флаг `voicegen_key_configured` верный.
- Маршруты сервера: `/api/projects/<id>/voice` и `/voice/select`.

Node: `tests/voice_studio.test.mjs`, по образцу существующих UI-тестов. Проверить:
- текст по умолчанию из сценария;
- счётчик и списание;
- окно подтверждения перед запуском;
- выбор дорожки кружком;
- переход в монтаж подставляет дорожку `voice`.

Перед сдачей прогони:
```
.\.venv\Scripts\python.exe -m unittest tests.test_voicegen
.\.venv\Scripts\python.exe -m unittest tests.test_app
node --test tests/voice_studio.test.mjs tests/montage_tools.test.mjs
node --check imagegen/static/voice-studio.mjs imagegen/static/app.js imagegen/static/montage-editor.mjs
git diff --check
```
Тесты, которые были красными до твоих правок, перечислены в `docs/TEST_BASELINE.md` и в отчёте Claude по монтажу: 3 известных падения в монтажных тестах. Новых красных быть не должно.

## 7. Что сдать

Короткий отчёт в `CODEX_REPORT_voicegen_stage1.md`:
- список изменённых и новых файлов;
- что сделано по пунктам 1–6;
- результаты тестов в виде цифр;
- что не сделано или сделано иначе, и почему.

Ключ VoiceGen в отчёт не писать.
