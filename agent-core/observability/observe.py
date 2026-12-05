"""Запись и отправка трасс через OTLP/HTTP в формате JSON. Локальный буфер позволяет повторить экспорт без повторного запуска задачи."""
from contextlib import contextmanager
import json
import secrets
import time
from urllib.request import Request, urlopen


def record(db, task, name, start, end, parent, span=None, status="ok", attrs=None):
    attrs = attrs or {}
    fields = {"task_id":task["id"], "session_id":task["session"], **attrs}
    event = {"trace_id":task["trace"], **fields, "operation":name, "status":status,
             "duration_ms":round((end-start)/1e6, 3)}
    print(json.dumps(event, ensure_ascii=True), flush=True)
    body = {"traceId":task["trace"], "spanId":span or secrets.token_hex(8),
            "name":name, "kind":1, "startTimeUnixNano":str(start), "endTimeUnixNano":str(end),
            "status":{"code":1 if status=="ok" else 2},
            "attributes":[{"key":k,"value":{"stringValue":str(v)}} for k,v in fields.items()]}
    if parent:
        body["parentSpanId"] = parent
    db.execute("INSERT INTO spans(body) VALUES(?)", (json.dumps(body),))


class Trace:
    def __init__(self, db, task):
        self.db, self.task = db, task
        self.parents = [task["parent"]]
        self.details = []

    @contextmanager
    def span(self, name):
        start = time.time_ns()
        parent = self.parents[-1]
        span = secrets.token_hex(8)
        self.parents.append(span)
        info = {"status":"ok"}
        self.details.append(info)

        try:
            yield info
        except BaseException:
            info["status"] = "error"
            raise
        finally:
            self.parents.pop()
            self.details.pop()
            record(self.db,self.task,name,start,time.time_ns(),parent,span,info.pop("status"),info)

    def usage(self, usage):
        if isinstance(usage, dict):
            for key in ("prompt_tokens","completion_tokens"):
                if type(usage.get(key)) is int:
                    self.details[-1][key] = usage[key]


def export(db, endpoint):
    rows = db.execute("SELECT seq,body FROM spans WHERE exported=0 ORDER BY seq LIMIT 100").fetchall()
    if not rows:
        return

    spans = [json.loads(r["body"]) for r in rows]
    resource = {"attributes":[{"key":"service.name","value":{"stringValue":"academy-agent"}}]}
    body = {"resourceSpans":[{"resource":resource,"scopeSpans":[{"scope":{"name":"harness"},"spans":spans}]}]}
    req = Request(endpoint, data=json.dumps(body).encode(), headers={"Content-Type":"application/json"})

    with urlopen(req, timeout=2) as response:
        payload = json.loads(response.read() or b"{}")
        if int(payload.get("partialSuccess", {}).get("rejectedSpans", 0)):
            return
    db.execute("UPDATE spans SET exported=1 WHERE seq<=?", (rows[-1]["seq"],))

