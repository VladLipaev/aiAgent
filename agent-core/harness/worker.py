from contextlib import closing
import json
from pathlib import Path
import threading
import time

from agent.core import Agent, EmptyModelResponse, Gateway
from harness.memory import Encoder, fact_input, lookup, search
from observability.observe import Trace, export, langfuse_export_settings, record
from sandbox.sandbox_client import Sandbox, SandboxUnavailable
from harness.store import claim, connect, history, worker_lock, write
from tools.web_search import create_web_search
from tools.reminders import register_reminder_tools

from tools.calendar import (
    register_calendar_tools,
    register_external_calendar_tools,
)

def register_configured_calendars(registry, cfg):
    calendar_dir = Path(__file__).resolve().parents[1] / ".state"
    credentials = calendar_dir / "google-oauth-client.json"
    if credentials.is_file():
        try:
            from calendar_integration.google import get_service
        except ModuleNotFoundError:
            print("Google Calendar: установите зависимости из agent-core/requirements-calendar.txt.",
                  flush=True)
        else:
            service = get_service(credentials, calendar_dir / "google-token.json")
            register_calendar_tools(registry, service)

    external_calendar_url = cfg.get("EXTERNAL_CALENDAR_URL")
    if external_calendar_url:
        register_external_calendar_tools(registry, external_calendar_url)


def recover(db):
    with write(db):
        for task in db.execute("SELECT * FROM tasks WHERE state='running'").fetchall():
            db.execute("UPDATE tasks SET state='interrupted',result=? WHERE id=?",
                       ("Воркер остановился во время задачи. Проверьте результат инструментов перед новым запросом.",task["id"]))
            record(db,task,"task",task["created"],time.time_ns(),None,task["parent"],"error")


def process(db, cfg, encoder, sandbox=Sandbox, gateway_factory=Gateway):
    task = claim(db)
    if task is None:
        return False
    trace = Trace(db,task)
    now = time.time_ns()
    record(db,task,"queue.wait",task["created"],now,task["parent"])
    messages = history(db,task)
    query, owner = task["query"], task["owner"]
    fact = None
    status = "done"
    try:
        with trace.span("worker"):
            if query.startswith("/session "):
                answer = "Сессия "+task["session"]
            elif query == "/reset":
                messages.clear()
                answer = "История этой сессии очищена."
            elif query.startswith("/fact "):
                row = lookup(db,owner,query[6:].strip())
                answer = f"{row[0]} = {row[1]}" if row else "Запись не найдена."
            elif (pair := fact_input(query)):
                key, value = pair
                with trace.span("memory.save"):
                    fact = (owner,key,value,json.dumps(encoder(key+" "+value)))
                answer = "Запомнил: "+key
                messages.extend([{"role":"user","content":query},{"role":"assistant","content":answer}])
            else:
                with closing(sandbox()) as ws:
                    ws.registry.add(
                        name="web_search",
                        description=(
                            "Ищет информацию в интернете и возвращает заголовки, ссылки "
                            "и краткие фрагменты найденных страниц.\n\n"

                            "ОБЯЗАТЕЛЬНО вызывай этот инструмент, если запрос пользователя "
                            "зависит от актуальной или внешней информации:\n"
                            "- текущая погода и прогнозы;\n"
                            "- новости и текущие события;\n"
                            "- курсы валют и текущие цены;\n"
                            "- расписания и актуальные версии программ;\n"
                            "- последние изменения законодательства;\n"
                            "- поиск внешних ресурсов;\n"
                            "- проверка утверждений и сравнение актуальных сведений.\n\n"

                            "НЕ вызывай инструмент для задач, которые можно решить без "
                            "актуальных внешних данных:\n"
                            "- объяснение алгоритмов и концепций;\n"
                            "- решение математических задач;\n"
                            "- помощь с кодом на основе предоставленного контекста;\n"
                            "- редактирование предоставленного текста.\n\n"

                            "Если пользователь явно просит найти информацию в интернете, "
                            "всегда используй инструмент. Не утверждай, что выполнил поиск, "
                            "если инструмент фактически не вызывался. Основывай ответ "
                            "на результатах поиска, не выдумывай источники и факты."
                        ),
                        schema={
                            "type": "object",
                            "properties": {
                                "query": {
                                    "type": "string",
                                    "description": "Поисковый запрос",
                                },
                                "max_results": {
                                    "type": "integer",
                                    "description": "Количество результатов от 1 до 10",
                                    "default": 5,
                                },
                            },
                            "required": ["query"],
                        },
                        handler=create_web_search(cfg.get("TAVILY_API_KEY", "")),
                    )
                    register_reminder_tools(
                            ws.registry,
                            db,
                            owner,
                            task["channel"],
                            task["destination"],
                        )
                    register_configured_calendars(ws.registry, cfg)
                    if query == "/tools":
                        answer = "\n".join(ws.registry.handlers)
                    elif query == "/skills":
                        answer = json.dumps(ws.skills(),ensure_ascii=False)
                    else:
                        with trace.span("memory.search"):
                            hits = search(db,owner,query,encoder)
                        facts = json.dumps([{"key":k,"value":v} for _,k,v in hits],ensure_ascii=False)
                        gateway = gateway_factory(cfg["LLM_GATEWAY_URL"], cfg["LLM_MODEL"],
                                                  cfg.get("LLM_GATEWAY_KEY",""),
                                                  on_usage=lambda usage: trace.usage(usage, cfg["LLM_MODEL"]))
                        gateway.trace_headers = lambda: {
                            "traceparent": f"00-{task['trace']}-{trace.parents[-1]}-01",
                            "X-Task-Id":task["id"], "X-Session-Id":task["session"]}

                        def checkpoint(event):
                            db.execute("UPDATE tasks SET partial=? WHERE id=?",
                                       (json.dumps(messages,ensure_ascii=False),task["id"]))
                            if event["event"] == "request":
                                trace.details[-1]["compacted"] = event["compacted"]

                        # В трассу попадают имена зарегистрированных инструментов.
                        def span(name):
                            if name.startswith("tool.") and name[5:] not in ws.registry.handlers:
                                name = "tool.unknown"
                            return trace.span(name)

                        agent = Agent(gateway,ws,ws.registry,int(cfg.get("CONTEXT_WINDOW",64000)),
                                      int(cfg.get("OUTPUT_RESERVE",2048)),checkpoint,span,facts)
                        answer = agent.run(messages,query)
                        if hits:
                            answer += "\n\nИз памяти: "+"; ".join(f"{k} ({s:.2f})" for s,k,_ in hits)
    except Exception as exc:
        status = "failed"
        # Передаём код HTTP и тип ошибки. Текст исключения может содержать личные данные.
        cause = exc.__cause__
        code = getattr(cause, "code", None)
        answer = ("Шлюз: HTTP "+str(code) if isinstance(code,int) else "Ошибка: "+type(exc).__name__)
        if isinstance(exc, SandboxUnavailable):
            answer = "Песочница недоступна. Проверьте docker info и docker compose build sandbox."
        if isinstance(exc, EmptyModelResponse):
            answer = "Модель дважды вернула пустой ответ. Повторите запрос."
        if code == 429:
            answer += " (лимит шлюза)"
    with write(db):
        if status=="done":
            db.execute("INSERT OR REPLACE INTO sessions VALUES(?,?,?)",
                       (owner,task["session"],json.dumps(messages, ensure_ascii=False)))
            if fact:
                db.execute("INSERT OR REPLACE INTO facts VALUES(?,?,?,?)",fact)
        db.execute("UPDATE tasks SET state=?,result=?,partial=? WHERE id=?",
                   (status,answer,None if status=="done" else json.dumps(messages),task["id"]))
        record(db,task,"task",task["created"],time.time_ns(),None,task["parent"],"ok" if status=="done" else "error")
    return True


def export_loop(path, settings, stop):
    with closing(connect(path)) as db:
        failed = False
        while not stop.wait(1):
            try:
                export(db, *settings)
                failed = False
            except (OSError, ValueError) as exc:
                if not failed:
                    print(json.dumps({"operation": "export.langfuse", "status": "error",
                                      "error": type(exc).__name__, "http_status": getattr(exc, "code", None)}),
                          flush=True)
                    failed = True
                stop.wait(4)


def run(cfg):
    path = cfg["STATE_DB"]
    settings = langfuse_export_settings(cfg)
    with closing(connect(path)) as db, worker_lock(path):
        recover(db)
        encoder = Encoder(cfg["MEMORY_MODEL_PATH"])
        stop = threading.Event()
        thread = None
        if settings:
            thread = threading.Thread(target=export_loop, args=(path, settings, stop), daemon=True)
            thread.start()
        try:
            while True:
                if not process(db,cfg,encoder):
                    time.sleep(.2)
        finally:
            if thread:
                stop.set()
                thread.join(3)

