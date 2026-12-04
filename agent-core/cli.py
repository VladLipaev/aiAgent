import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
from core import Agent, Gateway, Registry
from mcp_client import Server
from workspace import Workspace, local_shell


def load_settings(path):
    settings = {}
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator or not key.strip().isidentifier():
                raise ValueError(f"{path.name}, строка {number}: ожидается ИМЯ=значение")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            settings[key.strip()] = value
    return {**settings, **os.environ}


class CliParser(argparse.ArgumentParser):
    def error(self, message):
        message = message.replace("unrecognized arguments:", "неизвестные параметры:")
        message = message.replace("expected one argument", "укажи значение параметра")
        message = message.replace("argument ", "параметр ")
        self.exit(2, f"{self.prog}: ошибка: {message}\n")


def main():
    parser = CliParser(add_help=False, description="Интерактивный запуск агента.", usage=argparse.SUPPRESS)
    parser._optionals.title = "Параметры запуска"
    parser.add_argument("-h", "--help", action="help", help="Показать справку и выйти")
    parser.add_argument("--root", type=Path, default=Path.cwd(), metavar="КАТАЛОГ", help="Корень рабочего каталога")
    parser.add_argument("--mcp", type=Path, metavar="ФАЙЛ", help="Путь к доверенному файлу JSON с настройками серверов MCP")
    parser.add_argument("--local-shell", action="store_true", help="Разрешить выполнение команд в учебной виртуальной машине или контейнере")
    args = parser.parse_args()
    try:
        settings = load_settings(Path(__file__).with_name(".env"))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    base = settings.get("LLM_GATEWAY_URL")
    model = settings.get("LLM_MODEL")
    ws = Workspace(args.root, local_shell if args.local_shell else None)
    registry = Registry(ws)
    history = []
    with ExitStack() as stack:
        if args.mcp:
            config = json.loads(args.mcp.read_text(encoding="utf-8"))
            for name, argv in config.items():
                command, *params = argv
                server = Server([sys.executable if command == "@python" else command, *params],
                                args.mcp.resolve().parent)
                stack.callback(server.close)
                registry.attach(name, server)
        agent = None
        if base and model:
            gateway = Gateway(base, model, settings.get("LLM_GATEWAY_KEY", ""))
            agent = Agent(gateway, ws, registry,
                          window=int(settings.get("CONTEXT_WINDOW", "64000")),
                          reserve=int(settings.get("OUTPUT_RESERVE", "2048")),
                          emit=lambda event: print(json.dumps(event), file=sys.stderr))
        print("/tools  /skills  /reset  /exit")
        while True:
            try:
                query = input("агент > ").strip()
            except (KeyboardInterrupt, EOFError):
                return
            if query == "/exit":
                return
            if query == "/tools":
                print(*registry.handlers, sep="\n")
            elif query == "/skills":
                print(ws.skills())
            elif query == "/reset":
                history.clear()
            elif query and agent is None:
                print("Для диалога заполни LLM_GATEWAY_URL и LLM_MODEL в .env рядом с cli.py "
                      "и перезапусти CLI.")
            elif query:
                try:
                    print(agent.run(history, query))
                except (ValueError, KeyError, OSError) as exc:
                    print(f"Ошибка: {exc}", file=sys.stderr)


if __name__ == "__main__":
    main()
