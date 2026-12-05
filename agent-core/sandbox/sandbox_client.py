from pathlib import Path

from agent.core import Registry
from sandbox.mcp_client import Server

ROOT = Path(__file__).resolve().parents[2]


class SandboxUnavailable(RuntimeError):
    pass


class Sandbox:
    """На каждый ход запускается отдельный процесс MCP со своим состоянием проверки инструкций."""
    def __init__(self):
        # Данные модели передаются через стандартный ввод. Аргументы запуска Docker заданы в коде.
        try:
            self.server = Server(["docker", "compose", "run", "--rm", "--no-deps", "-T", "sandbox"], ROOT, quiet=True)
        except (OSError, ValueError) as exc:
            raise SandboxUnavailable("Проверьте docker info и docker compose build sandbox.") from exc
        try:
            self.context = self.server.request("workspace/context", {})
            self.reviewed = {}
            self.registry = Registry()
            for tool in self.server.tools():
                self.registry.add(tool["name"], tool["description"], tool["inputSchema"],
                                  self.handler(tool["name"]))
        except BaseException:
            self.close()
            raise

    def handler(self, name):
        def invoke(**kwargs):
            result = self.server.request("tools/call", {"name": name, "arguments": kwargs})
            return result["content"][0]["text"]
        return invoke

    def rules(self, path):
        return self.context["rules"]

    def skills(self):
        return self.context["skills"]

    def close(self):
        self.server.close()
