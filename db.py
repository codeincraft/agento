"""
Storage: Postgres when DATABASE_URL is set, otherwise local SQLite files.

- Locally (no DATABASE_URL): chatbot.db and faiss_db/ in DATA_DIR, as before.
- On Vercel (DATABASE_URL from Neon): everything lives in Postgres, because
  Vercel containers are temporary and their disk is wiped when they shut down.

Write SQL with %s placeholders; they are converted for SQLite automatically.
"""

from __future__ import annotations

import os
import sqlite3
import threading

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
USE_POSTGRES = bool(DATABASE_URL)

DATA_DIR = os.getenv("DATA_DIR", ".")
CHAT_DB_PATH = os.path.join(DATA_DIR, "chatbot.db")
FAISS_DB_PATH = os.path.join(DATA_DIR, "faiss_db")

_lock = threading.Lock()

if USE_POSTGRES:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    # prepare_threshold=None: Neon's pooled URL goes through PgBouncer, which
    # does not support prepared statements.
    pool = ConnectionPool(
        DATABASE_URL,
        min_size=1,
        max_size=5,
        kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row},
        open=True,
    )
    BLOB = "BYTEA"
else:
    os.makedirs(DATA_DIR, exist_ok=True)
    _sqlite = sqlite3.connect(CHAT_DB_PATH, check_same_thread=False)
    _sqlite.row_factory = sqlite3.Row
    BLOB = "BLOB"


def make_checkpointer():
    """LangGraph checkpointer for the active backend."""
    if USE_POSTGRES:
        from langgraph.checkpoint.postgres import PostgresSaver

        saver = PostgresSaver(pool)
        saver.setup()  # creates/migrates the checkpoint tables; safe to repeat
        return saver

    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = sqlite3.connect(database=CHAT_DB_PATH, check_same_thread=False)
    return SqliteSaver(conn)


def execute(sql: str, params: tuple = (), fetch: str | None = None):
    """Run one statement. fetch: None, "one" or "all"; rows come back as dicts."""
    if USE_POSTGRES:
        with pool.connection() as conn:
            cur = conn.execute(sql, params)
            if fetch == "one":
                return cur.fetchone()
            if fetch == "all":
                return cur.fetchall()
            return None

    with _lock:
        cur = _sqlite.execute(sql.replace("%s", "?"), params)
        _sqlite.commit()
        if fetch == "one":
            row = cur.fetchone()
            return dict(row) if row else None
        if fetch == "all":
            return [dict(r) for r in cur.fetchall()]
        return None
