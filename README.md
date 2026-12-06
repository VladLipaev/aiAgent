# aiAgent

Учебный агент с Telegram и CLI, общей памятью, Docker-песочницей и
трассировкой. Модель подключается через LiteLLM. Можно использовать
локальную модель или API внешнего провайдера.

## Установка на Windows

Нужны Python 3.10+ и Docker Desktop в режиме Linux containers. Все
команды выполняйте в PowerShell из корня проекта.

Для локального запуска можно использовать
[Ollama](https://ollama.com/download/windows). Например, запустите
Ollama и скачайте Qwen командой `ollama pull qwen2.5:3b`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r agent-core/requirements-memory.txt
.\.venv\Scripts\python.exe -m pip install -r agent-core/requirements-calendar.txt
.\.venv\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path agent-core/.env)) { Copy-Item agent-core/.env.example agent-core/.env }
```

| Файл | Что настроить |
| --- | --- |
| `.env` | Задайте разные ключи `PROXY_INTERNAL_KEY` и `GATEWAY_KEY` с префиксом `sk-`. Для локальной модели оставьте `PROVIDER_API_KEY` пустым и поставьте `INPUT_USD_PER_MILLION=0` и `OUTPUT_USD_PER_MILLION=0`. |
| `agent-core/.env` | Скопируйте значение `GATEWAY_KEY` в `LLM_GATEWAY_KEY`. Для Telegram укажите `TELEGRAM_TOKEN` от [BotFather](https://t.me/BotFather) и свой числовой `TELEGRAM_OWNER_ID`. Для CLI эти два поля можно оставить пустыми. |

В `litellm.yaml` маршрут `course-model` настроен на Qwen через Ollama
как пример. Для другой модели обновите параметры этого маршрута.

### Настройка внешнего календаря

В `agent-core/.env` укажите URL календаря в формате ICS:

```env
EXTERNAL_CALENDAR_URL=https://calendar.google.com/calendar/ical/ru.russian%23holiday%40group.v.calendar.google.com/public/basic.ics
```

Можно использовать другой публично доступный ICS-календарь. Если
переменная не задана, инструмент внешнего календаря не регистрируется.

### Настройка личного Google Calendar

Для работы с личным календарём необходимо настроить OAuth 2.0 и
предоставить приложению доступ к Google Calendar API. Файл OAuth-клиента
и полученный токен используются для авторизации. Они хранятся в
`agent-core/.state/`.

## Запуск

```powershell
docker compose build sandbox gateway
docker compose up -d litellm gateway jaeger
docker compose ps
```

Запускайте процессы в отдельных окнах PowerShell из корня проекта.

| Процесс | Команда |
| --- | --- |
| Воркер для обоих интерфейсов | `.\.venv\Scripts\python.exe agent-core/cli.py worker` |
| Воркер планировщика напоминаний | `.\.venv\Scripts\python.exe agent-core/harness/reminders_worker.py` |
| Telegram | `.\.venv\Scripts\python.exe agent-core/cli.py telegram` |
| CLI | `.\.venv\Scripts\python.exe agent-core/cli.py --session my_session` |

**Важно:** для работы напоминаний необходимо постоянно держать запущенными оба воркера: основной и воркер планировщика напоминаний.

## Быстрая проверка

1. В личном чате с ботом отправьте `/session my_session`, затем «Моё
   кодовое слово Телефон. Ответь "принято"». В CLI спросите «Какое
   кодовое слово я назвал?». Ожидается «Телефон».
2. В CLI попросите вызвать `shell` с командой
   `printf КАКОЙ-ТО_ТЕКСТ > my_session.txt`, затем прочитать
   `my_session.txt` через `read`. Ожидается `КАКОЙ-ТО_ТЕКСТ`. Откройте
   трассировку ответа в `http://localhost:16686/trace/<trace_id>` и
   найдите `tool.shell` и `tool.read`. Расход виден на [дашборде
   шлюза](http://127.0.0.1:4100/?hours=1).
3. Введите `Запомни напиток = Я люблю пить зелёный чай`. Переключитесь
   через `/session fresh` и спросите «Что я предпочитаю пить?». Для
   точного поиска введите `/fact напиток`.
4. Чтобы показать отказ по бюджету, временно задайте `BUDGET_TOKENS=0`
   в корневом `.env` и выполните
   `docker compose up -d --force-recreate --no-deps gateway`. Запрос к
   модели получит HTTP 429. Верните прежний лимит и повторите команду.
5. Проверьте напоминания: попросите агента создать напоминание, затем
   запросите список активных напоминаний. Проверьте отмену одного из
   них.
6. Проверьте личный календарь: запросите события за определённый
   период, затем попробуйте создать, изменить и удалить тестовое
   событие.
7. Проверьте внешний календарь запросом «Какие праздники будут в январе
   2027 года?». Агент должен получить события через
   `external_calendar_list_events`.

Тесты без ключей и платных вызовов запускаются командой
`python -m unittest discover -s agent-core -v`. Для проверки контейнера
выполните `\.venv\Scripts\python.exe agent-core/cli.py sandbox-check`.

## Напоминания

Реализована работа с напоминаниями через инструменты:

- `create_reminder` --- создать напоминание с указанием текста и
  времени.
- `list_reminders` --- получить список активных напоминаний.
- `cancel_reminder` --- отменить напоминание по его ID.

Напоминания сохраняются в SQLite. Время создания передаётся в формате
ISO 8601 с указанием часового пояса.

Для работы планировщика необходимо отдельно запустить его воркер
`agent-core/harness/reminders_worker.py`. Воркер должен работать
параллельно с основным воркером агента.

## Личный Google Calendar

Реализована интеграция с личным Google Calendar через Google Calendar
API и OAuth 2.0.

Агент может работать с личными событиями пользователя с помощью
инструментов:

- `calendar_list_events` --- получить события за указанный период.
- `calendar_create_event` --- создать событие.
- `calendar_update_event` --- изменить существующее событие.
- `calendar_delete_event` --- удалить событие.

Данные авторизации хранятся в каталоге `agent-core/.state/`.

## Внешний календарь

Реализована поддержка внешних календарей в формате ICS. В качестве
примера используется публичный календарь государственных праздников
России.

- Загрузка календаря по HTTPS.
- Разбор событий в формате ICS.
- Поддержка повторяющихся событий.
- Получение событий за заданный период.
- Сортировка событий по времени начала.
- Преобразование событий в общую модель `CalendarEvent`.

Для работы с внешним календарём используется инструмент
`external_calendar_list_events`. Внешний календарь доступен только для
чтения и не смешивается с личным расписанием пользователя.

## Где лежит код

| Папка в `agent-core` | Назначение |
| --- | --- |
| `agent/` | Агентный цикл и реестр инструментов |
| `harness/` | Воркер, очередь и память |
| `interfaces/` | Telegram |
| `gateway/` | Бюджет, учёт токенов и дашборд |
| `sandbox/` | Файловые инструменты, shell и MCP |
| `observability/` | Логи и трассировка |
| `tools/` | Инструменты агента, включая веб-поиск, календарь и напоминания |
| `calendar_integration/` | Интеграции с Google Calendar и внешними ICS-календарями |
| `tests/` | Автоматические тесты |

Для остановки нажмите Ctrl+C в окнах воркера и бота, затем выполните
`docker compose down`.
