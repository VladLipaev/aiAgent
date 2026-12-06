
"""Планировщик отправки напоминаний."""
from contextlib import closing
import time
import traceback

from harness.store import connect, worker_lock, write
from interfaces.telegram_api import create_api


def claim_due(db):
    """Атомарно забрать одно наступившее напоминание."""
    with write(db):
        row = db.execute(
            """SELECT * FROM reminders
            WHERE state = 'pending' AND remind_at <= ?
            ORDER BY remind_at
            LIMIT 1""",
            (int(time.time()),),
        ).fetchone()

        if row is None:
            return None

        cursor = db.execute(
            """UPDATE reminders
            SET state = 'sending'
            WHERE id = ? AND state = 'pending'""",
            (row["id"],),
        )

        if cursor.rowcount != 1:
            return None

        return dict(row)


def set_state(db, reminder_id, state):
    """Изменить состояние напоминания."""
    with write(db):
        db.execute(
            "UPDATE reminders SET state = ? WHERE id = ?",
            (state, reminder_id),
        )


def run(cfg):
    """Запустить постоянную проверку и отправку напоминаний."""
    if not cfg.get("TELEGRAM_TOKEN"):
        raise ValueError("Заполните TELEGRAM_TOKEN")

    api = create_api(cfg)

    with closing(connect(cfg["STATE_DB"])) as db:
        with worker_lock(cfg["STATE_DB"], "reminders"):
            # Восстановить задания, оставшиеся в обработке после остановки.
            with write(db):
                db.execute(
                    """UPDATE reminders
                    SET state = 'pending'
                    WHERE state = 'sending'"""
                )

            print("Reminder worker запущен.", flush=True)

            while True:
                reminder = claim_due(db)

                if reminder is None:
                    time.sleep(1)
                    continue

                try:
                    if reminder["channel"] != "telegram":
                        raise ValueError(
                            f"Неподдерживаемый канал: {reminder['channel']}"
                        )

                    api(
                        "sendMessage",
                        {
                            "chat_id": reminder["destination"],
                            "text": reminder["message"],
                        },
                    )

                    set_state(db, reminder["id"], "sent")
                    print(
                        f"Напоминание {reminder['id']} отправлено.",
                        flush=True,
                    )

                except Exception:
                    traceback.print_exc()
                    try:
                        set_state(db, reminder["id"], "pending")
                    except Exception:
                        traceback.print_exc()

                    time.sleep(3)
