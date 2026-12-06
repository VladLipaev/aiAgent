import argparse
from contextlib import closing
import os
from pathlib import Path
import time

from harness.store import connect, enqueue, valid_session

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
    parser = CliParser(description="Консоль владельца и процессы харнесса")
    parser.add_argument(
        "mode",
        choices=[
            "chat",
            "worker",
            "telegram",
            "reminder-worker",
            "sandbox-check",
            "memory-check",
        ],
        nargs="?",
        default="chat",
    )
    parser.add_argument("--session", default="main")
    parser.add_argument("--ask", help="Один запрос с ожиданием ответа")
    parser.add_argument("--result", help="Прочитать сохранённый результат CLI по id")
    args = parser.parse_args()
    base = Path(__file__).resolve().parent
    cfg = {"STATE_DB":str(base/".state"/"queue.sqlite"),"OWNER_ID":"owner",
           "MEMORY_MODEL_PATH":"sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
           "OTLP_ENDPOINT":"http://127.0.0.1:4318/v1/traces",
           "LLM_GATEWAY_URL":"http://127.0.0.1:4100/v1","LLM_MODEL":"course-model",
           **load_settings(base/".env")}
    if args.mode=="worker":
        from harness.worker import run
        return run(cfg)
    if args.mode=="telegram":
        from interfaces.telegram_bot import run
        return run(cfg)
    if args.mode == "reminder-worker":
        from harness.reminders_worker import run
        return run(cfg)
    if args.mode=="memory-check":
        from harness.memory import Encoder, search
        import json
        vec = Encoder(cfg["MEMORY_MODEL_PATH"])
        with closing(connect(":memory:")) as db:
            for key, value in [("напиток","Я люблю пить зелёный чай"),("редактор","Я пишу код в Vim")]:
                db.execute("INSERT INTO facts VALUES(?,?,?,?)",("demo",key,value,json.dumps(vec(key+" "+value))))
            hits = search(db,"demo","Что я предпочитаю пить?",vec)
            print(hits)
            if not hits or hits[0][1]!="напиток":
                raise SystemExit(1)
        return
    if args.mode=="sandbox-check":
        from sandbox.sandbox_client import Sandbox
        with closing(Sandbox()) as sandbox:
            result = sandbox.handler("shell")(command="printf SANDBOX_OK > sandbox-proof.txt")
            content = sandbox.handler("read")(path="sandbox-proof.txt")
            isolation = sandbox.handler("shell")(command=(
                'test "$(id -u)" = 10001 && test "$PWD" = /work && '
                'test ! -S /var/run/docker.sock && test ! -e /state && '
                'test -z "$OPENAI_API_KEY$PROVIDER_API_KEY$TELEGRAM_TOKEN$LLM_GATEWAY_KEY" && '
                'test ! -e /sys/class/net/eth0 && echo ISOLATION_OK'))
            echo = sandbox.handler("demo__echo")(text="MCP_OK")
            print(result,content,isolation,echo,sep="\n")
            if (not result.startswith("exit_code=0") or content!="SANDBOX_OK"
                    or "ISOLATION_OK" not in isolation or "MCP_OK" not in echo):
                raise SystemExit(1)
        return
    if not valid_session(args.session):
        parser.error("Некорректное имя сессии")
    with closing(connect(cfg["STATE_DB"])) as db:
        session = args.session
        while True:
            if args.result:
                task = args.result
            else:
                try:
                    query = args.ask if args.ask is not None else input(session+"> ").strip()
                except (KeyboardInterrupt, EOFError):
                    return
                if query == "/exit" or not query:
                    if args.ask is not None or query == "/exit":
                        return
                    continue
                if query.startswith("/session ") and valid_session(query[9:].strip()):
                    session = query[9:].strip()
                task = enqueue(db,cfg["OWNER_ID"],session,"cli","console",query)
                print("task_id="+task,flush=True)
            while True:
                row = db.execute("SELECT * FROM tasks WHERE id=? AND owner=? AND channel='cli'",
                                 (task,cfg["OWNER_ID"])).fetchone()
                if not row:
                    parser.error("Задача CLI не найдена")
                if row["state"] not in ("queued","running"):
                    print(row["result"],"trace_id="+row["trace"],sep="\n")
                    break
                time.sleep(.2)
            if args.ask is not None or args.result:
                return


if __name__ == "__main__":
    main()
