"""Операции с напоминаниями в SQLite."""
import time
import uuid

from harness.store import write


def create(db, owner, channel, destination, message, remind_at):
    """Создать напоминание. remind_at — Unix timestamp в секундах."""
    if not message.strip():
        raise ValueError("Текст напоминания не может быть пустым.")

    if remind_at <= int(time.time()):
        raise ValueError("Время напоминания должно быть в будущем.")

    reminder_id = uuid.uuid4().hex

    with write(db):
        db.execute(
            """INSERT INTO reminders(
                id, owner, channel, destination, message,
                remind_at, state, created
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)""",
            (
                reminder_id,
                owner,
                channel,
                destination,
                message.strip(),
                remind_at,
                int(time.time()),
            ),
        )

    return reminder_id


def get_pending(db, owner):
    """Получить активные напоминания владельца."""
    return db.execute(
        """SELECT * FROM reminders
        WHERE owner = ? AND state = 'pending'
        ORDER BY remind_at""",
        (owner,),
    ).fetchall()


def cancel(db, owner, reminder_id):
    """Отменить напоминание владельца."""
    with write(db):
        cursor = db.execute(
            """UPDATE reminders
            SET state = 'cancelled'
            WHERE id = ? AND owner = ? AND state = 'pending'""",
            (reminder_id, owner),
        )

    return cursor.rowcount > 0
