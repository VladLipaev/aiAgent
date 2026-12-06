"""Локальная запись трасс и экспорт в Langfuse через OTLP/HTTP."""
from base64 import b64encode
from contextlib import contextmanager
import json
import secrets
import time
from urllib.request import Request, urlopen


def langfuse_export_settings(cfg):
    public = cfg.get("LANGFUSE_PUBLIC_KEY")
    secret = cfg.get("LANGFUSE_SECRET_KEY")
    if not public and not secret:
        return None
    if not public or not secret:
        raise ValueError("Для Langfuse задайте LANGFUSE_PUBLIC_KEY и LANGFUSE_SECRET_KEY.")
    host = cfg.get("LANGFUSE_BASE_URL") or "https://cloud.langfuse.com"
    auth = b64encode(f"{public}:{secret}".encode()).decode("ascii")
    return host.rstrip("/") + "/api/public/otel/v1/traces", {
        "Authorization": f"Basic {auth}",
        "x-langfuse-ingestion-version": "4",
    }


def record(db, task, name, start, end, parent, span=None, status="ok", attrs=None):
    attrs = attrs or {}
    fields = {"task_id":task["id"], "session_id":task["session"], **attrs}
    event = {"trace_id":task["trace"], **fields, "operation":name, "status":status,
             "duration_ms":round((end-start)/1e6, 3)}
    print(json.dumps(event, ensure_ascii=True), flush=True)
    if name == "task":
        fields["langfuse.session.id"] = task["session"]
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
        if name == "model.complete":
            info["langfuse.observation.type"] = "generation"
        elif name.startswith("tool."):
            info["langfuse.observation.type"] = "tool"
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

    def usage(self, usage, model):
        fields = self.details[-1]
        fields["langfuse.observation.model.name"] = model
        if not isinstance(usage, dict):
            return
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        if all(type(count) is int and count >= 0 for count in (prompt, completion)):
            fields["prompt_tokens"] = prompt
            fields["completion_tokens"] = completion
            fields["langfuse.observation.usage_details"] = json.dumps(
                {"input": prompt, "output": completion}
            )
        cost = usage.get("gateway_cost_nanousd")
        if type(cost) is int and cost >= 0:
            fields["langfuse.observation.cost_details"] = json.dumps({"total": cost / 10**9})


def export(db, endpoint, headers):
    rows = db.execute("SELECT seq,body FROM spans WHERE exported=0 ORDER BY seq LIMIT 100").fetchall()
    if not rows:
        return

    spans = [json.loads(r["body"]) for r in rows]
    resource = {"attributes":[{"key":"service.name","value":{"stringValue":"academy-agent"}}]}
    body = {"resourceSpans":[{"resource":resource,"scopeSpans":[{"scope":{"name":"harness"},"spans":spans}]}]}
    req = Request(endpoint, data=json.dumps(body).encode(),
                  headers={"Content-Type":"application/json", **headers})

    with urlopen(req, timeout=2) as response:
        payload = json.loads(response.read() or b"{}")
        if int(payload.get("partialSuccess", {}).get("rejectedSpans", 0)):
            return
    db.execute("UPDATE spans SET exported=1 WHERE seq<=?", (rows[-1]["seq"],))

