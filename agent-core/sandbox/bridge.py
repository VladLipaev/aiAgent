"""Интерфейс MCP через стандартные потоки. Образ Docker содержит код инструментов и демонстрационные файлы."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys

from agent.core import Registry
from sandbox.mcp_client import Server
from sandbox.workspace import Workspace, local_shell


def serve(workspace, registry, source, output):
    for line in source:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        reply = {"jsonrpc": "2.0", "id": msg["id"]}
        try:
            method = msg["method"]
            if method == "initialize":
                value = {"protocolVersion": msg["params"]["protocolVersion"],
                         "capabilities": {"tools": {}}, "serverInfo": {"name": "workspace", "version": "1"}}
            elif method == "tools/list":
                value = {"tools": [{"name": s["function"]["name"],
                                    "description": s["function"]["description"],
                                    "inputSchema": s["function"]["parameters"]} for s in registry.specs]}
            elif method == "workspace/context":
                value = {"rules": workspace.rules("."), "skills": workspace.skills()}
            elif method == "tools/call":
                params = msg["params"]
                result = registry.handlers[params["name"]](**params["arguments"])
                value = {"content": [{"type": "text", "text": str(result)[:12000]}]}
            else:
                raise ValueError("Unknown method")
            reply["result"] = value
        except Exception as exc:
            reply["error"] = {"code": -32000, "message": str(exc)[:500]}
        print(json.dumps(reply), file=output, flush=True)


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    workspace = Workspace("/work", local_shell)
    registry = Registry(workspace)
    with ExitStack() as stack:
        for name, argv in json.loads((base / "mcp.example.json").read_text()).items():
            command, *args = argv
            server = Server([sys.executable if command == "@python" else command, *args], base, quiet=True)
            stack.callback(server.close)
            registry.attach(name, server)
        serve(workspace, registry, sys.stdin, sys.stdout)
