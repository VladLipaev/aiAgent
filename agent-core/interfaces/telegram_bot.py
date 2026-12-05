from contextlib import closing
import json
import threading
import time
from urllib.request import Request, urlopen

from harness.store import connect, enqueue, setting, valid_session, worker_lock


def accept(db,cfg,update):
    msg = update.get("message", {})
    chat = msg.get("chat", {})
    text = msg.get("text", "").strip()

    if (str(msg.get("from",{}).get("id")) != cfg["TELEGRAM_OWNER_ID"] or chat.get("type") != "private"
            or str(chat.get("id")) != cfg["TELEGRAM_OWNER_ID"] or not text):
        return

    destination = str(chat["id"])
    session = setting(db,"session:telegram:"+destination,"main")
    select = text.startswith("/session ") and valid_session(text[9:].strip())
    if select:
        session = text[9:].strip()
    elif text.startswith("/session"):
        text = "/session "+session

    return enqueue(db,cfg["OWNER_ID"],session,"telegram",destination,text,
                   f"tg:{destination}:{msg['message_id']}",select)


def deliver(db,api,owner,destination):
    row = db.execute("""SELECT * FROM tasks WHERE channel='telegram' AND delivered=0
        AND owner=? AND destination=? AND state IN ('done','failed','interrupted')
        ORDER BY seq LIMIT 1""",(owner,destination)).fetchone()
    if not row:
        return False

    text = (row["result"] or "(пустой ответ)")+"\ntrace_id="+row["trace"]
    start = row["sent"]
    chunk = text[start:start+2000]
    api("sendMessage",{"chat_id":row["destination"],"text":chunk})
    end = start+len(chunk)
    db.execute("UPDATE tasks SET sent=?,delivered=? WHERE id=?", (end,int(end>=len(text)),row["id"]))

    return True


def run(cfg):
    if not cfg.get("TELEGRAM_TOKEN") or not cfg.get("TELEGRAM_OWNER_ID","").isdigit():
        raise ValueError("Заполните TELEGRAM_TOKEN и TELEGRAM_OWNER_ID")

    def api(method,body):
        req = Request("https://api.telegram.org/bot"+cfg["TELEGRAM_TOKEN"]+"/"+method,
                      json.dumps(body).encode(), {"Content-Type":"application/json"})
        with urlopen(req,timeout=35) as response:
            result = json.load(response)
        if not result["ok"]:
            raise ValueError("Telegram API rejected request")
        return result["result"]

    stop = threading.Event()

    def sender():
        with closing(connect(cfg["STATE_DB"])) as db:
            while not stop.is_set():
                try:
                    if deliver(db,api,cfg["OWNER_ID"],cfg["TELEGRAM_OWNER_ID"]):
                        continue
                except (OSError,ValueError):
                    stop.wait(3)
                stop.wait(.3)
    thread = threading.Thread(target=sender,daemon=True)

    try:
        with closing(connect(cfg["STATE_DB"])) as db, worker_lock(cfg["STATE_DB"],"telegram"):
            thread.start()
            while True:
                offset = int(setting(db,"telegram_offset","0"))
                try:
                    for update in api("getUpdates",{"offset":offset,"timeout":20,"allowed_updates":["message"]}):
                        accept(db,cfg,update)
                        db.execute("INSERT OR REPLACE INTO settings VALUES('telegram_offset',?)",(str(update["update_id"]+1),))
                except (OSError,ValueError):
                    time.sleep(3)
    finally:
        stop.set()

