# aiAgent

Учебный агент с Telegram и CLI, общей памятью, Docker-песочницей и трассировкой. Модель подключается через LiteLLM. Можно использовать локальную модель или API внешнего провайдера.

## Установка на Windows

Нужны Python 3.10+ и Docker Desktop в режиме Linux containers. Все команды выполняйте в PowerShell из корня проекта.

Для локального запуска можно использовать [Ollama](https://ollama.com/download/windows). Например, запустите Ollama и скачайте Qwen командой `ollama pull qwen2.5:3b`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r agent-core/requirements-memory.txt
.\.venv\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path agent-core/.env)) { Copy-Item agent-core/.env.example agent-core/.env }
```

| Файл | Что настроить |
| --- | --- |
| `.env` | Задайте разные ключи `PROXY_INTERNAL_KEY` и `GATEWAY_KEY` с префиксом `sk-`. Для локальной модели оставьте `PROVIDER_API_KEY` пустым и поставьте `INPUT_USD_PER_MILLION=0` и `OUTPUT_USD_PER_MILLION=0`. |
| `agent-core/.env` | Скопируйте значение `GATEWAY_KEY` в `LLM_GATEWAY_KEY`. Для Telegram укажите `TELEGRAM_TOKEN` от [BotFather](https://t.me/BotFather) и свой числовой `TELEGRAM_OWNER_ID`. Для CLI эти два поля можно оставить пустыми. |

В `litellm.yaml` маршрут `course-model` настроен на Qwen через Ollama как пример. Для другой модели обновите параметры этого маршрута.

## Запуск

```powershell
docker compose build sandbox gateway
docker compose up -d litellm gateway jaeger
docker compose ps
```

Запускайте процессы в отдельных окнах PowerShell из корня проекта.

| Процесс | Команда                                                             |
| --- |---------------------------------------------------------------------|
| Воркер для обоих интерфейсов | `.\.venv\Scripts\python.exe agent-core/cli.py worker`               |
| Telegram | `.\.venv\Scripts\python.exe agent-core/cli.py telegram`             |
| CLI | `.\.venv\Scripts\python.exe agent-core/cli.py --session my_session` |

## Быстрая проверка

1. В личном чате с ботом отправьте `/session my_session`, затем «Моё кодовое слово Телефон. Ответь “принято”». В CLI спросите «Какое кодовое слово я назвал?». Ожидается «Телефон».
2. В CLI попросите вызвать `shell` с командой `printf КАКОЙ-ТО_ТЕКСТ > my_session.txt`, затем прочитать `my_session.txt` через `read`. Ожидается `КАКОЙ-ТО_ТЕКСТ`. Откройте трассировку ответа в `http://localhost:16686/trace/<trace_id>` и найдите `tool.shell` и `tool.read`. Расход виден на [дашборде шлюза](http://127.0.0.1:4100/?hours=1).
3. Введите `Запомни напиток = Я люблю пить зелёный чай`. Переключитесь через `/session fresh` и спросите «Что я предпочитаю пить?». Для точного поиска введите `/fact напиток`.
4. Чтобы показать отказ по бюджету, временно задайте `BUDGET_TOKENS=0` в корневом `.env` и выполните `docker compose up -d --force-recreate --no-deps gateway`. Запрос к модели получит HTTP 429. Верните прежний лимит и повторите команду.

Тесты без ключей и платных вызовов запускаются командой `python -m unittest discover -s agent-core -v`. Для проверки контейнера выполните `.\.venv\Scripts\python.exe agent-core/cli.py sandbox-check`.

## Где лежит код

| Папка в `agent-core` | Назначение |
| --- | --- |
| `agent/` | Агентный цикл и реестр инструментов |
| `harness/` | Воркер, очередь и память |
| `interfaces/` | Telegram |
| `gateway/` | Бюджет, учёт токенов и дашборд |
| `sandbox/` | Файловые инструменты, shell и MCP |
| `observability/` | Логи и трассировка |
| `tests/` | Автоматические тесты |

Для остановки нажмите Ctrl+C в окнах воркера и бота, затем выполните `docker compose down`.
