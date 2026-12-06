"""Локальное хранилище. Каждый клиент открывает своё соединение с SQLite и использует короткие транзакции записи."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time
import uuid


def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS tasks(
      seq INTEGER PRIMARY KEY, id TEXT UNIQUE, owner TEXT, session TEXT, channel TEXT, destination TEXT,
      external TEXT UNIQUE, query TEXT, created INTEGER, trace TEXT, parent TEXT,
      state TEXT, result TEXT, partial TEXT, sent INTEGER DEFAULT 0, delivered INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS sessions(owner TEXT, session TEXT, history TEXT, PRIMARY KEY(owner,session));
    CREATE TABLE IF NOT EXISTS facts(owner TEXT, key TEXT, value TEXT, vector TEXT, PRIMARY KEY(owner,key));
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS spans(seq INTEGER PRIMARY KEY, body TEXT, exported INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS reminders(
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    channel TEXT NOT NULL,
    destination TEXT NOT NULL,
    message TEXT NOT NULL,
    remind_at INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    created INTEGER NOT NULL
);
    """)
    return db


@contextmanager
def write(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def setting(db, key, default):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def valid_session(session):
    return re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", session) is not None


def enqueue(db, owner, session, channel, destination, query, external=None, select_session=False):
    if not valid_session(session):
        raise ValueError("Имя сессии: 1–48 латинских букв, цифр, '-' или '_'.")
    with write(db):
        if external:
            row = db.execute("SELECT id FROM tasks WHERE external=?", (external,)).fetchone()
            if row:
                return row[0]
        task = uuid.uuid4().hex
        db.execute("""INSERT INTO tasks(id,owner,session,channel,destination,external,query,
                   created,trace,parent,state) VALUES(?,?,?,?,?,?,?,?,?,?, 'queued')""",
                   (task,owner,session,channel,destination,external,query,time.time_ns(),
                    secrets.token_hex(16),secrets.token_hex(8)))
        if select_session:
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", ("session:"+channel+":"+destination,session))
        from observability.observe import record
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task,)).fetchone()
        record(db,row,"receive."+channel,row["created"],time.time_ns(),row["parent"])
    return task


def claim(db):
    with write(db):
        row = db.execute("SELECT * FROM tasks WHERE state='queued' ORDER BY seq LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE tasks SET state='running' WHERE id=?", (row["id"],))
        return row


def history(db, task):
    row = db.execute("SELECT history FROM sessions WHERE owner=? AND session=?",
                     (task["owner"], task["session"])).fetchone()
    return json.loads(row[0]) if row else []


@contextmanager
def worker_lock(path, role="worker"):
    # ОС освобождает блокировку отдельной базы SQLite при завершении процесса.
    lock = sqlite3.connect(str(path)+"."+role, timeout=0)
    try:
        lock.execute("CREATE TABLE IF NOT EXISTS singleton(id INTEGER)")
        lock.execute("BEGIN EXCLUSIVE")
        yield
    finally:
        lock.close()

