"""Тесты харнесса без сети. HTTP-вызовы, ответы модели и эмбеддинги задаются в тестах."""
from contextlib import closing, redirect_stdout
from http.client import parse_headers
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from sandbox.bridge import serve
from agent.core import Registry, Gateway
from sandbox.mcp_client import Server
from harness.memory import lookup
from gateway.meter import Ledger, Handler
from observability.observe import export, langfuse_export_settings
from harness.store import claim, connect, enqueue, history, worker_lock
from interfaces.telegram_bot import accept, deliver
from harness.worker import process, recover
from sandbox.workspace import Workspace


class Socket:
    def __init__(self, path, body=b"", key="sk-test"):
        method = "POST" if body else "GET"
        self.input = io.BytesIO((f"{method} {path} HTTP/1.0\r\nAuthorization: Bearer {key}\r\n"
                                 f"Content-Length: {len(body)}\r\n\r\n").encode()+body)
        self.output = io.BytesIO()

    def makefile(self, mode, buffering):
        return self.input

    def sendall(self, data):
        self.output.write(data)


class HarnessTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/"state.sqlite"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.cfg = {"OWNER_ID":"alice","TELEGRAM_OWNER_ID":"42","LLM_MODEL":"course-model",
                    "LLM_GATEWAY_URL":"http://gateway/v1","LLM_GATEWAY_KEY":"sk-test","OUTPUT_RESERVE":"8"}
        self.env = {"MODEL_INPUT_CEILING":"100","BUDGET_TOKENS":"1000","GATEWAY_KEY":"sk-test",
                    "UPSTREAM_URL":"http://proxy/v1","UPSTREAM_KEY":"internal",
                    "INPUT_USD_PER_MILLION":"1","OUTPUT_USD_PER_MILLION":"2"}
        self.ledger = Ledger(self.root/"ledger",self.env)
        self.server = SimpleNamespace(ledger=self.ledger,settings=self.env)
        self.log = io.StringIO()
        out = redirect_stdout(self.log)
        out.__enter__()
        self.addCleanup(out.__exit__,None,None,None)

    def response(self, path, data=b"", key="sk-test"):
        sock = Socket(path,data,key)
        Handler(sock,("offline",0),self.server)
        header,body = sock.output.getvalue().split(b"\r\n\r\n",1)
        status, _, headers = header.partition(b"\r\n")
        return int(status.split()[1]), parse_headers(io.BytesIO(headers)), body

    def http(self, path, data=b"", key="sk-test"):
        code, _, body = self.response(path, data, key)
        return code, body

    def request(self, req, timeout):
        code, headers, data = self.response("/v1/chat/completions",req.data)
        if code!=200:
            raise HTTPError(req.full_url,code,"",{},None)
        response = io.BytesIO(data)
        response.headers = headers
        return response

    def telegram(self, text, n=1, sender=42):
        return accept(self.db,self.cfg,{"message":{"message_id":n,"text":text,"from":{"id":sender},
                                                   "chat":{"id":42,"type":"private"}}})

    def sandbox(self):
        ws = Workspace(self.root)
        ws.registry = Registry(ws)
        ws.close = lambda: None
        return ws

    def task(self, task_id):
        return self.db.execute("SELECT * FROM tasks WHERE id=?",(task_id,)).fetchone()

    def test_channels_history_tools_meter_and_trace(self):
        self.assertIsNone(self.telegram("intruder",sender=7))
        self.telegram("/session demo")
        first = self.telegram("Прочитай proof.txt",2)
        self.assertEqual(self.telegram("Прочитай proof.txt",2),first)
        second = enqueue(self.db,"alice","demo","cli","console","Что было в файле?")
        (self.root/"proof.txt").write_text("private proof")
        calls = []

        def upstream(req,timeout):
            self.assertEqual(req.full_url,"http://proxy/v1/chat/completions")
            body = json.loads(req.data)
            self.assertEqual(body["model"],"course-model")
            calls.append(body)
            msg = {"content":"прочитано","role":"assistant"}
            if len(calls)==1:
                msg.update(content=None, tool_calls=[{"id":"c","type":"function","function":
                    {"name":"read","arguments":json.dumps({"path":"proof.txt"})}}])
            return io.BytesIO(json.dumps({"choices":[{"finish_reason":"tool_calls" if len(calls)==1 else "stop",
                "message":msg}],"usage":{"prompt_tokens":12,"completion_tokens":3}}).encode())

        with patch("agent.core.urlopen",self.request),patch("gateway.meter.urlopen",upstream):
            for _ in range(3):
                self.assertTrue(process(self.db,self.cfg,None,self.sandbox))
        self.assertEqual(self.task(second)["state"],"done")
        self.assertIn("private proof",str(calls[-1]["messages"]))
        with closing(connect(self.path)) as restored:
            messages = history(restored,self.task(first))
        self.assertEqual([m["role"] for m in messages],["user","assistant","tool","assistant","user","assistant"])
        self.assertEqual(messages[2]["tool_call_id"],"c")
        sent = []
        while deliver(self.db,lambda m,b:sent.append(b),"alice","42"):
            pass
        self.assertEqual(len(sent),2)
        self.assertTrue(all(b["chat_id"]=="42" for b in sent))
        self.assertEqual(self.task(second)["delivered"],0)
        code,html = self.http("/?hours=1")
        self.assertEqual(code,200)
        self.assertIn(b"<td>36</td><td>9</td>",html)
        self.assertIn(b"0.000054",html)
        spans = [json.loads(r[0]) for r in self.db.execute("SELECT body FROM spans")]
        trace = [s for s in spans if s["traceId"]==self.task(first)["trace"]]
        self.assertEqual({s["name"] for s in trace},
                         {"task","receive.telegram","queue.wait","worker","model.complete","memory.search","tool.read"})
        ids = {s["spanId"] for s in trace}
        self.assertTrue(all(s["parentSpanId"] in ids for s in trace if s["name"]!="task"))
        self.assertNotIn("private proof",self.log.getvalue())
        self.assertNotIn("Что было",self.log.getvalue())
        self.assertNotIn("sk-test",self.log.getvalue())

        settings = langfuse_export_settings({
            "LANGFUSE_BASE_URL": "https://langfuse.example/",
            "LANGFUSE_PUBLIC_KEY": "public",
            "LANGFUSE_SECRET_KEY": "secret",
        })
        with patch("observability.observe.urlopen",return_value=io.BytesIO(b"{}")) as collector:
            export(self.db, *settings)
            request = collector.call_args.args[0]
            self.assertEqual(request.full_url, "https://langfuse.example/api/public/otel/v1/traces")
            self.assertEqual(request.get_header("Authorization"), "Basic cHVibGljOnNlY3JldA==")
            self.assertEqual(request.get_header("X-langfuse-ingestion-version"), "4")
            self.assertNotIn(b"private proof", request.data)
            exported_spans = json.loads(request.data)["resourceSpans"][0]["scopeSpans"][0]["spans"]
            generations = [span for span in exported_spans if span["name"] == "model.complete"]
            self.assertEqual(len(generations), 3)
            for span in generations:
                attrs = {item["key"]: item["value"]["stringValue"] for item in span["attributes"]}
                self.assertEqual(attrs["langfuse.observation.type"], "generation")
                self.assertEqual(attrs["langfuse.observation.model.name"], "course-model")
                self.assertEqual(json.loads(attrs["langfuse.observation.usage_details"]),
                                 {"input": 12, "output": 3})
                self.assertEqual(json.loads(attrs["langfuse.observation.cost_details"]), {"total": 0.000018})
        self.assertEqual(self.db.execute("SELECT count(*) FROM spans WHERE exported=0").fetchone()[0],0)

    def test_fact_exact_and_semantic_in_new_session(self):
        def vec(text):
            return [1.,0.] if "чай" in text or "кружку" in text else [0.,1.]
        for message in ("Запомни напиток = зелёный чай","запомни редактор = Vim","/fact напиток"):
            key = enqueue(self.db,"alice","old","cli","console",message)
            process(self.db,self.cfg,vec,self.sandbox)
        self.assertEqual(self.task(key)["result"],"напиток = зелёный чай")
        self.assertIsNone(lookup(self.db,"bob","напиток"))
        new = enqueue(self.db,"alice","fresh","cli","console","Что налить в кружку?")
        with patch.object(Gateway,"complete",return_value={"content":"чай"}) as model:
            process(self.db,self.cfg,vec,self.sandbox)
        messages = model.call_args.args[0]
        self.assertEqual(len(messages),2)
        self.assertIn("зелёный чай",messages[0]["content"])
        self.assertNotIn("Vim",messages[0]["content"])
        self.assertIn("напиток (1.00)",self.task(new)["result"])

    def test_interruption_lock_and_failed_turn(self):
        first = self.telegram("possible side effect")
        second = self.telegram("queued",2)
        with worker_lock(self.path):
            with self.assertRaises(sqlite3.OperationalError),worker_lock(self.path):
                pass
            self.assertEqual(claim(self.db)["id"],first)
        with worker_lock(self.path):
            recover(self.db)
            self.assertEqual(self.task(first)["state"],"interrupted")
            with patch.object(Gateway,"complete",side_effect=ValueError("private error")):
                process(self.db,self.cfg,None,self.sandbox)
        self.assertEqual(self.task(second)["state"],"failed")
        self.assertIn("queued",self.task(second)["partial"])
        self.assertEqual(history(self.db,self.task(second)),[])
        self.assertNotIn("private error",self.task(second)["result"])
        self.assertIsNone(claim(self.db))

    def test_budget_rejects_before_forward_and_retains_uncertain_call(self):
        self.server.ledger = Ledger(self.root/"limited",{**self.env,"BUDGET_USD":"0.000130"})
        query = json.dumps({"model":"course-model","max_tokens":8,"messages":[]}).encode()
        reply = io.BytesIO(b'{"usage":{"prompt_tokens":12,"completion_tokens":5}}')
        with patch("gateway.meter.urlopen",return_value=reply) as upstream:
            self.assertEqual(self.http("/v1/chat/completions",query)[0],200)
            self.assertEqual(self.http("/v1/chat/completions",query)[0],429)
            self.assertEqual(upstream.call_count,1)
        with patch("gateway.meter.urlopen",side_effect=OSError):
            self.server.ledger = Ledger(self.root/"pending",{**self.env,"BUDGET_TOKENS":"108"})
            self.assertEqual(self.http("/v1/chat/completions",query)[0],502)
        with patch("gateway.meter.urlopen") as upstream:
            self.assertEqual(self.http("/v1/chat/completions",query)[0],429)
            self.assertEqual(self.http("/v1/chat/completions",query,key="bad")[0],401)
            self.assertEqual(self.http("/v1/chat/completions",query.replace(b"course-model",b"unknown"))[0],400)
            upstream.assert_not_called()

    def test_unknown_price_and_missing_usage(self):
        meter = Ledger(self.root/"unknown",{**self.env,"INPUT_USD_PER_MILLION":""})
        key = meter.reserve(8)
        self.assertFalse(meter.settle(key,{}))
        self.assertTrue(meter.settle(key,{"prompt_tokens":10,"completion_tokens":2}))
        self.assertIn("Стоимость неизвестна для 1",meter.dashboard(1))

    def test_cli_and_worker_processes(self):
        cli = [sys.executable,str((Path(__file__).resolve().parents[1] / "cli.py"))]
        env = {**os.environ,"STATE_DB":str(self.path),"OWNER_ID":"alice","PYTHONIOENCODING":"utf-8"}
        worker = subprocess.Popen([*cli,"worker"],env=env,stdout=subprocess.DEVNULL)
        try:
            def console(*args):
                return subprocess.check_output([*cli,*args],env=env,encoding="utf-8",timeout=10)
            output = console("--session","demo","--ask","/reset")
            self.assertIn("История этой сессии очищена",output)
            task = next(line[8:] for line in output.splitlines() if line.startswith("task_id="))
            self.assertIn("trace_id="+self.task(task)["trace"],console("--result",task))
        finally:
            worker.terminate()
            worker.wait(timeout=5)

    def test_sandbox_bridge_protocol_and_child_mcp(self):
        # Проверяем протокол входа в песочницу с временным каталогом и тестовым MCP-сервером echo.
        echo = (Path(__file__).resolve().parents[1] / "sandbox/example_server.py")
        ws = self.sandbox()
        with closing(Server([sys.executable,str(echo)],self.root)) as server:
            ws.registry.attach("demo",server)
            frames = [
                {"method":"workspace/context"},
                {"method":"tools/list"},
                {"method":"tools/call","params":{"name":"demo__echo","arguments":{"text":"MCP_OK"}}},
                {"method":"tools/call","params":{"name":"read","arguments":{"path":"../outside"}}},
            ]
            wire = io.StringIO("\n".join(json.dumps({"id":i,**msg}) for i,msg in enumerate(frames)))
            out = io.StringIO()
            serve(ws,ws.registry,wire,out)
        context, catalogue, response, denied = map(json.loads,out.getvalue().splitlines())
        self.assertIn("skills",context["result"])
        self.assertIn("shell",[tool["name"] for tool in catalogue["result"]["tools"]])
        self.assertIn("MCP_OK",response["result"]["content"][0]["text"])
        self.assertIn("error",denied)

