"""
Human-readable names for chat threads.

LangGraph's checkpointer keys every conversation by a `thread_id`. We keep
that id as an internal UUID (so nothing in the checkpointer changes), and
store a friendly title next to it in a small `threads` table in the same
database (SQLite locally, Postgres when DATABASE_URL is set; see db.py).

A title comes from, in order of preference:
  1. a name the user picked for the chat,
  2. the first sentence of the user's first message,
  3. a random two-word name such as "Curious Falcon".
"""

from __future__ import annotations

import random
import re
import uuid
from datetime import datetime, timezone

from langchain_core.messages import HumanMessage

import db
from backend import checkpoint

MAX_TITLE_LENGTH = 60

_ADJECTIVES = [
    "Amber", "Bold", "Bright", "Calm", "Clever", "Cosmic", "Curious", "Daring",
    "Gentle", "Golden", "Happy", "Hidden", "Lucky", "Lunar", "Mellow", "Misty",
    "Nimble", "Quiet", "Rapid", "Silver", "Snowy", "Solar", "Swift", "Velvet",
    "Vivid", "Wandering", "Wise", "Witty",
]
_NOUNS = [
    "Aurora", "Badger", "Comet", "Falcon", "Fern", "Fox", "Galaxy", "Harbor",
    "Heron", "Lantern", "Maple", "Meadow", "Nebula", "Orchid", "Otter", "Owl",
    "Panda", "Pebble", "Phoenix", "Quasar", "River", "Sparrow", "Summit",
    "Tiger", "Willow", "Zephyr",
]

db.execute(
    """
    CREATE TABLE IF NOT EXISTS threads (
        id         TEXT PRIMARY KEY,
        title      TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def random_title() -> str:
    return f"{random.choice(_ADJECTIVES)} {random.choice(_NOUNS)}"


def title_from_message(text: str) -> str:
    """First sentence of `text`, cut at a word boundary. Random name if empty."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return random_title()

    first_sentence = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    first_sentence = first_sentence.rstrip(".!? ") or first_sentence

    if len(first_sentence) > MAX_TITLE_LENGTH:
        cut = first_sentence[:MAX_TITLE_LENGTH].rsplit(" ", 1)[0]
        first_sentence = (cut or first_sentence[:MAX_TITLE_LENGTH]) + "…"

    return first_sentence[0].upper() + first_sentence[1:]


def clean_title(title: str | None) -> str | None:
    title = re.sub(r"\s+", " ", title or "").strip()
    return title[:MAX_TITLE_LENGTH] if title else None


def create_thread(title: str | None = None, first_message: str | None = None) -> dict:
    """Create a thread and return it. Title: chosen name > first sentence > random."""
    thread = {
        "id": str(uuid.uuid4()),
        "title": clean_title(title) or title_from_message(first_message or ""),
        "created_at": _now(),
        "updated_at": _now(),
    }
    db.execute(
        "INSERT INTO threads (id, title, created_at, updated_at) VALUES (%s, %s, %s, %s)",
        (thread["id"], thread["title"], thread["created_at"], thread["updated_at"]),
    )
    return thread


def get_thread(thread_id: str) -> dict | None:
    return db.execute("SELECT * FROM threads WHERE id = %s", (thread_id,), fetch="one")


def rename_thread(thread_id: str, title: str) -> dict | None:
    title = clean_title(title)
    if not title:
        return get_thread(thread_id)
    db.execute("UPDATE threads SET title = %s WHERE id = %s", (title, thread_id))
    return get_thread(thread_id)


def touch_thread(thread_id: str) -> None:
    """Mark a thread as recently active so it moves to the top of the list."""
    db.execute("UPDATE threads SET updated_at = %s WHERE id = %s", (_now(), thread_id))


def delete_thread(thread_id: str) -> None:
    checkpoint.delete_thread(thread_id)
    db.execute("DELETE FROM threads WHERE id = %s", (thread_id,))


def list_threads() -> list[dict]:
    """All threads, most recently active first."""
    return db.execute("SELECT * FROM threads ORDER BY updated_at DESC", fetch="all")


def backfill_existing_threads() -> int:
    """
    Give a name to threads that were created before titles existed
    (e.g. from the old Streamlit app), using their first user message.
    Only needed for the local SQLite database: Postgres starts fresh.
    """
    if db.USE_POSTGRES:
        return 0

    latest: dict[str, str] = {}
    for ckpt in checkpoint.list(None):
        thread_id = ckpt.config["configurable"]["thread_id"]
        ts = ckpt.checkpoint.get("ts") or _now()
        if ts > latest.get(thread_id, ""):
            latest[thread_id] = ts

    known = {r["id"] for r in db.execute("SELECT id FROM threads", fetch="all")}

    added = 0
    for thread_id, ts in latest.items():
        if thread_id in known:
            continue

        first_message = ""
        tuple_ = checkpoint.get_tuple({"configurable": {"thread_id": thread_id}})
        if tuple_:
            for message in tuple_.checkpoint.get("channel_values", {}).get("messages", []):
                if isinstance(message, HumanMessage) and isinstance(message.content, str):
                    first_message = message.content
                    break

        db.execute(
            "INSERT INTO threads (id, title, created_at, updated_at) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (id) DO NOTHING",
            (thread_id, title_from_message(first_message), ts, ts),
        )
        added += 1

    return added
