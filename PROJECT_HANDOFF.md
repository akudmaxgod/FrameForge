# FrameForge — Передача проекта в новый чат (Codex Handoff)

Актуально на **23.09.2026**.

---

## 1. Назначение и концепция проекта

**FrameForge** — локальное веб-приложение для генерации кинематографических раскадровок по сценариям.
- **Рабочая директория:** `C:\Users\Administrator\Documents\Codex\2026-09-16\image-generator-mvp\outputs\ImageGenerator`
- **Локальный URL:** `http://127.0.0.1:8765`
- **Python Runtime:** `C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe`
- **Сервис генерации:** **Google Flow** (нейросети Google Flow с сохранением консистентности персонажей и локаций) и локальный ComfyUI.

---

## 2. КРИТИЧЕСКИЕ ПРАВИЛА И ОГРАНИЧЕНИЯ

> [!IMPORTANT]
> 1. **НЕ ВСТРАИВАТЬ КАСТОМНЫЙ КОД ВНУТРЬ GOOGLE FLOW:** пользователь не модифицирует исходный код Google Flow.
> 2. **Интеграция со стороны клиента:** скрипт выполняется в браузере пользователя, связывается с FrameForge REST API по `http://127.0.0.1:8765`, вставляет промпты в стандартное поле Google Flow, запускает генерацию и передает полученные кадры обратно в FrameForge.

---

## 3. Архитектура и REST API для интеграции с Google Flow

```mermaid
flowchart TD
  User[Пользователь] --> GF_Tab[Вкладка Google Flow]
  GF_Tab <--> ClientScript[Интеграционный скрипт браузера]
  ClientScript -- 1. Получение активного проекта и промптов --> FF_API[FrameForge API :8765]
  ClientScript -- 2. Вставка промпта и старт генерации --> GF_Tab
  GF_Tab -- 3. Готовое изображение --> ClientScript
  ClientScript -- 4. Загрузка кадров POST /api/scenes/:id/upload --> FF_API
```

### Доступные REST API эндпоинты FrameForge:
| Метод | Эндпоинт | Описание |
|---|---|---|
| `GET` | `/api/projects` | Список всех проектов |
| `GET` | `/api/projects/current` | ID активного проекта |
| `GET` | `/api/projects/<id>/prompts` | Скомпилированные кинематографические промпты для сцен |
| `POST` | `/api/characters/<id>/upload` | Загрузка сгенерированного портрета персонажа |
| `POST` | `/api/locations/<id>/upload` | Загрузка сгенерированного референса локации |
| `POST` | `/api/scenes/<id>/upload` | Загрузка сгенерированного кадра сцены раскадровки |

---

## 4. Текущее состояние кодовой базы

- **Все 116 тестов успешно проходят (`Ran 116 tests ... OK`)**.
- Устаревший экспериментальный код автопилота и симуляции кликов удален из бэкенда и фронтенда.
- Кодовая база чистая, стабильная и готова к разработке нового интеграционного скрипта.

---

## 5. Команды для запуска

```powershell
cd C:\Users\Administrator\Documents\Codex\2026-09-16\image-generator-mvp\outputs\ImageGenerator
& "C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -m imagegen.server
```

## Обновление 23.09.2026: bridge v5.2

Существующий клиентский скрипт исправлен; подробный список изменений, проверки и ограничения находятся в заключительном разделе HANDOVER_TASKS.md. Источник: `google_flow_autopilot.user.js`; выдаваемая сервером копия: `imagegen/static/google_flow_autopilot.user.js`. Проверка синхронности копий включена в `tests/flow_bridge.spec.mjs`. Интеграция с настоящим Google Flow ещё требует проверки; автоматическое прикрепление референсов не реализовано.

## Прогресс нового моста
Живая синхронизация подтверждена: в активный проект загружены и зафиксированы Emma и квартира, сохранены 6 сцен. Результат сцены 7 удерживается в Tampermonkey после ложного отклонения ФФ по приблизительному сходству с референсом. Проверка исправлена, 117 Python + 4 JS теста проходят. Для применения требуется перезапуск ФФ пользователем (Windows отказала агенту в остановке процесса). Подробности: integrations/flow-v1/README.md.
