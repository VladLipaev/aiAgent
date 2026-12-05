import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from agent.core import Agent, Gateway, Registry, prepare
from sandbox.mcp_client import Server
from sandbox.workspace import Workspace, local_shell


class CoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "demo"
        shutil.copytree(Path(__file__).resolve().parents[1] / "demo", self.root)
        self.ws = Workspace(self.root)
        self.reg = Registry(self.ws)

    def test_scoped_edit(self):
        target = "src/greeting.txt"
        with self.assertRaises(ValueError):
            self.ws.edit(target, "Привет!", "Здравствуйте!")
        rules = self.ws.instructions(target)
        self.assertLess(rules.index("[AGENTS.md]"), rules.index("src"))
        self.ws.edit(target, "Привет!", "Здравствуйте!")
        self.assertEqual(self.ws.read(target).strip(), "Здравствуйте!")
        with self.assertRaises(ValueError):
            self.ws.edit(target, "Привет!", "again")
        self.ws.instructions("new.txt")
        self.ws.edit("new.txt", "", "ok")
        with self.assertRaises(FileExistsError):
            self.ws.edit("new.txt", "", "overwrite")

    def test_tree_skills_and_boundary(self):
        self.assertIn("  greeting.txt", self.ws.tree())
        self.assertIn("project-review", self.ws.skills())
        self.assertIn("Построй дерево", self.ws.load_skill("project-review"))
        with self.assertRaises(ValueError):
            self.ws.read("../outside")

    def test_local_shell(self):
        cmd = "Write-Output CORE_OK" if sys.platform == "win32" else "printf CORE_OK"
        self.assertIn("exit_code=0\nCORE_OK", local_shell(cmd, self.root))

    def test_compaction(self):
        hist = [{"role": "user", "content": "previous"}, {"role": "assistant", "content": "a"*5000},
                {"role": "user", "content": "now"}, {"role": "assistant", "content": None,
                "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "read", "arguments": "{}"}}]},
                {"role": "tool", "content": "b"*5000, "tool_call_id": "c1"}]
        view = prepare(hist, "ROOT", [], 2000, 256)
        self.assertEqual(view[0]["content"], "ROOT")
        self.assertIn("previous", view[1]["content"])
        self.assertEqual(view[-2]["tool_calls"][0]["id"], view[-1]["tool_call_id"])
        self.assertEqual(len(hist[-1]["content"]), 5000)
        with self.assertRaises(ValueError):
            prepare(hist, "ROOT", [], 100, 256)

    def test_gateway_mcp_roundtrip(self):
        server = Server([sys.executable, str((Path(__file__).resolve().parents[1] / "sandbox/example_server.py").resolve())],
                        self.root)
        self.addCleanup(server.close)
        self.reg.attach("demo", server)
        requests = []

        class Mock(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, body))
                if len(requests) == 1:
                    message = {"role": "assistant", "content": None, "tool_calls": [
                        {"id": "1", "type": "function", "function": {
                            "name": "demo__echo", "arguments": '{"text":"demo-ok"}'}},
                        {"id": "2", "type": "function", "function": {
                            "name": "tree", "arguments": "{}"}}]}
                    reason = "tool_calls"
                else:
                    message = {"role": "assistant", "content": "done"}
                    reason = "stop"
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": message,
                                                        "finish_reason": reason}]}).encode())
        http = HTTPServer(("127.0.0.1", 0), Mock)
        self.addCleanup(http.server_close)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.shutdown)
        gateway = Gateway(f"http://127.0.0.1:{http.server_port}/v1", "course-model")
        self.assertEqual(Agent(gateway, self.ws, self.reg).run([], "demo"), "done")
        path, body = requests[1]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(body["model"], "course-model")
        self.assertIn("demo-ok", body["messages"][-2]["content"])
        self.assertEqual([x["tool_call_id"] for x in body["messages"][-2:]], ["1", "2"])


if __name__ == "__main__":
    unittest.main()
