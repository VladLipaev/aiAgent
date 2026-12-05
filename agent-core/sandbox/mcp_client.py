"""Синхронный клиент MCP через стандартные потоки ввода и вывода. Каждый сервер обрабатывает один запрос за раз."""
import json
import queue
import subprocess
import threading
import time


class Server:
    def __init__(self, argv, cwd, quiet=False):
        self.proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL if quiet else None,
                                     encoding="utf-8", errors="strict", bufsize=1)
        self.inbox = queue.Queue()
        self.sequence = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            info = self.request("initialize", {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "agent-core", "version": "1.0"}})
            if info["protocolVersion"] not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
                raise ValueError("Сервер предложил неподдерживаемую версию протокола MCP")
            if "tools" not in info["capabilities"]:
                raise ValueError("Сервер MCP не сообщил о поддержке инструментов")
            self.send({"method": "notifications/initialized"})
        except Exception:
            self.close()
            raise

    def _read(self):
        try:
            while line := self.proc.stdout.readline(1024 * 1024 + 1):
                if len(line) > 1024 * 1024 or self.inbox.qsize() > 128:
                    return
                self.inbox.put(json.loads(line))
        except (ValueError, OSError):
            pass
        finally:
            self.inbox.put(None)

    def send(self, message):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params):
        self.sequence += 1
        self.send({"id": self.sequence, "method": method, "params": params})
        deadline = time.monotonic() + 60
        while True:
            try:
                msg = self.inbox.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise ValueError(f"Сервер MCP не ответил вовремя на запрос {method}") from None
            if msg is None:
                raise ValueError("Соединение с процессом MCP прервано")
            if "method" in msg:
                if "id" in msg:
                    response = ({"result": {}} if msg["method"] == "ping" else
                                {"error": {"code": -32601, "message": "Метод не поддерживается"}})
                    self.send({"id": msg["id"], **response})
                continue
            if msg.get("id") == self.sequence:
                if "error" in msg:
                    raise ValueError(str(msg["error"]))
                return msg["result"]

    def tools(self):
        params = {}
        seen = set()
        while True:
            page = self.request("tools/list", params)
            yield from page["tools"]
            cursor = page.get("nextCursor")
            if not cursor:
                return
            if cursor in seen:
                raise ValueError("При запросе следующей страницы сервер MCP повторно вернул тот же курсор")
            seen.add(cursor)
            params = {"cursor": cursor}

    def close(self):
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.reader.join(timeout=1)
        self.proc.stdout.close()
