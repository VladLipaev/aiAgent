"""Шлюз учёта перед LiteLLM. Суммы хранятся в целых нанодолларах. Для каждой попытки сохраняется резерв."""
from contextlib import closing
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
import re
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
import uuid


class BudgetExceeded(Exception):
    pass


def units(value, multiplier):
    if value in ("", None):
        return None
    scaled = Decimal(value) * multiplier

    if not scaled.is_finite() or scaled < 0 or scaled != scaled.to_integral_value():
        raise ValueError("Invalid tariff or budget precision")

    return int(scaled)


class Ledger:
    def __init__(self, path, env):
        self.path = path
        self.limit = int(env["BUDGET_TOKENS"])
        self.ceiling = int(env["MODEL_INPUT_CEILING"])
        self.money = units(env.get("BUDGET_USD"), 10**9)
        self.rates = [units(env.get(k), 1000) for k in ("INPUT_USD_PER_MILLION", "OUTPUT_USD_PER_MILLION")]

        if self.limit < 0 or self.ceiling <= 0 or (self.money is not None and None in self.rates):
            raise ValueError("A USD budget needs both tariffs; check token limits")

        with closing(sqlite3.connect(path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS calls
                (id TEXT PRIMARY KEY, ts REAL, state TEXT, tokens INTEGER, amount INTEGER,
                 prompt INTEGER, completion INTEGER, cost INTEGER)""")

    def cost(self, prompt, completion):
        if None not in self.rates:
            return prompt * self.rates[0] + completion * self.rates[1]

    def reserve(self, output):
        tokens = self.ceiling + output
        amount = self.cost(self.ceiling, output)

        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            used, spent, unpriced = db.execute(
                "SELECT coalesce(sum(tokens),0),coalesce(sum(amount),0),count(*)-count(amount) FROM calls"
            ).fetchone()

            if used + tokens > self.limit or (self.money is not None and (unpriced or spent + amount > self.money)):
                raise BudgetExceeded
            key = uuid.uuid4().hex
            db.execute("INSERT INTO calls VALUES(?,?,'pending',?,?,NULL,NULL,NULL)",
                       (key, time.time(), tokens, amount))
            return key

    def settle(self, key, usage):
        if not isinstance(usage, dict):
            return False

        p, c = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if any(type(n) is not int or n < 0 for n in (p, c)):
            return False
        amount = self.cost(p, c)

        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE calls SET state='done',tokens=?,amount=?,prompt=?,completion=?,cost=? WHERE id=?",
                       (p+c, amount, p, c, amount, key))
        return True

    def dashboard(self, hours):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("""SELECT count(*),coalesce(sum(prompt),0),coalesce(sum(completion),0),
                coalesce(sum(cost),0),count(*)-count(cost),count(*)-count(prompt)
                FROM calls WHERE ts>=?""", (time.time()-hours*3600,)).fetchone()

        count, p, c, cost, unknown, pending = row

        return f"""<!doctype html><meta charset=utf-8><title>Расход шлюза</title>
        <style>body{{font:20px system-ui;max-width:48rem;margin:4rem auto}}td,th{{padding:12px}}</style>
        <h1>Расход шлюза</h1><form>Последние <input type=number min=1 max=87600 name=hours value={hours}>
        часов <button>Показать</button></form><table><tr><th>Запросы</th><th>Вход</th><th>Выход</th>
        <th>Известная стоимость, USD</th></tr><tr><td>{count}</td><td>{p}</td><td>{c}</td>
        <td>{Decimal(cost)/10**9:f}</td></tr></table><p>Стоимость неизвестна для {unknown} запросов.
        Без подтверждённого usage: {pending}. По ним сохранён резерв.</p>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, data, mime="application/json", cost=None):
        self.send_response(code)
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if cost is not None:
            self.send_header("X-Gateway-Cost-Nanousd", str(cost))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parts = urlsplit(self.path)
        if parts.path != "/":
            return self.send(404, b"{}")
        try:
            hours = int(parse_qs(parts.query).get("hours", ["24"])[0])
            if not 1 <= hours <= 87600:
                raise ValueError
        except ValueError:
            return self.send(400, b"{}")
        self.send(200, self.server.ledger.dashboard(hours).encode(), "text/html")

    def do_POST(self):
        env, ledger = self.server.settings, self.server.ledger
        if self.path != "/v1/chat/completions":
            return self.send(404, b"{}")
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer "+env["GATEWAY_KEY"]).encode()):
            return self.send(401, b"{}")

        started = time.monotonic()
        status = 400
        key = None
        data = b"{}"
        cost = None
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 4_000_000:
                raise ValueError
            body = json.loads(self.rfile.read(length))

            # Маршрут с учётом стоимости допускает один вариант ответа без потоковой передачи.
            if set(body) - {"model","messages","tools","max_tokens"} or body["model"] != "course-model":
                raise ValueError
            output = body["max_tokens"]

            if type(output) is not int or not 1 <= output <= ledger.ceiling:
                raise ValueError
            key = ledger.reserve(output)
            request = Request(env["UPSTREAM_URL"]+"/chat/completions", data=json.dumps(body).encode(),
                              headers={"Content-Type":"application/json","Authorization":"Bearer "+env["UPSTREAM_KEY"]})
            status = 502

            with urlopen(request, timeout=600) as response:
                data = response.read()
            usage = json.loads(data).get("usage")
            if ledger.settle(key, usage):
                cost = ledger.cost(usage["prompt_tokens"], usage["completion_tokens"])
                status = 200
        except BudgetExceeded:
            status = 429
        except HTTPError as exc:
            status = exc.code
        except (URLError, OSError, ValueError, KeyError, TypeError):
            pass

        parent = self.headers.get("traceparent","")
        correlation = {}
        if re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01",parent):
            correlation["trace_id"] = parent.split("-")[1]

        for field, header in (("task_id","X-Task-Id"),("session_id","X-Session-Id")):
            value = self.headers.get(header,"")
            if re.fullmatch(r"[A-Za-z0-9_-]{1,4}",value):
                correlation[field] = value

        print(json.dumps({**correlation,"operation":"gateway.chat","status":status,"request_id":key,
                          "duration_ms":round(1000*(time.monotonic()-started))}), flush=True)
        self.send(status, data if status == 200 else b'{"error":"request rejected or upstream unavailable"}',
                  cost=cost)


def make_server(address, ledger, env):
    http = ThreadingHTTPServer(address, Handler)
    http.ledger, http.settings = ledger, env
    return http


if __name__ == "__main__":
    make_server(("0.0.0.0",4100), Ledger("/state/calls.sqlite", os.environ), os.environ).serve_forever()

