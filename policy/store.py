"""
Saved records for the Store Associate Assistant, in data/assistant.db (not in git).

  handoffs   questions sent to a person: who it goes to, why, the policy
             sections the assistant checked, and the person's reply
  questions  every question asked, with how it was handled. The Assistant
             insights page reports on this (top topics, handoff rate, gaps)

Kept separate from the search index, which is rebuilt from the documents and
can be thrown away at any time; these records can't.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

STORE_PATH = Path(__file__).resolve().parent.parent / "data" / "assistant.db"

OPEN, ANSWERED, CLOSED = "open", "answered", "closed"

# Plain-English reasons shown to managers. Keys come from answer.py,
# verify.py, triage.py and the "Ask a manager" button.
REASONS = {
    "no_matching_section": "No policy section matched the question",
    "model_not_found": "The policies don't clearly answer it",
    "no_valid_citation": "The answer had no valid policy citation",
    "unreadable_reply": "The assistant's reply couldn't be read",
    "empty_answer": "The assistant gave an empty answer",
    "failed_check": "The answer failed the accuracy check",
    "associate_asked": "The associate asked for a person",
    "harassment": "Sensitive topic: harassment or discrimination",
    "pay": "Sensitive topic: pay or timecard",
    "accommodation": "Sensitive topic: accommodation or leave",
    "injury": "Sensitive topic: injury",
    "threat": "Sensitive topic: threat or violence",
    "theft": "Sensitive topic: possible theft",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS handoffs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    session_id    TEXT,            -- the chat it came from, so the reply can be shown there
    store         TEXT,
    role          TEXT,
    question      TEXT NOT NULL,
    route_to      TEXT NOT NULL,   -- 'Store manager', 'Human Resources', 'Loss Prevention'
    reason        TEXT NOT NULL,   -- a key of REASONS
    detail        TEXT,            -- e.g. what the accuracy check found
    bot_answer    TEXT,            -- what the associate was shown, if anything
    sections      TEXT,            -- JSON list of section citations checked
    status        TEXT NOT NULL DEFAULT 'open',
    reply         TEXT,
    replied_by    TEXT,
    replied_at    TEXT,
    doc_gap       INTEGER NOT NULL DEFAULT 0,  -- 1 = manager says the policies should cover this
    sample        INTEGER NOT NULL DEFAULT 0   -- 1 = generated sample activity, not a real question
);
CREATE TABLE IF NOT EXISTS questions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    session_id    TEXT,
    store         TEXT,
    role          TEXT,
    question      TEXT NOT NULL,
    status        TEXT,            -- answered / offline / not_found
    confidence    TEXT,            -- high / medium / low
    topic         TEXT,            -- sensitive topic key, or NULL
    reason        TEXT,
    cited         TEXT,            -- JSON list of cited section citations
    handoff_id    INTEGER,
    source        TEXT,
    elapsed_ms    INTEGER,
    sample        INTEGER NOT NULL DEFAULT 0   -- 1 = generated sample activity
);
"""


@dataclass
class Handoff:
    id: int
    created_at: str
    session_id: str | None
    store: str | None
    role: str | None
    question: str
    route_to: str
    reason: str
    detail: str | None
    bot_answer: str | None
    sections: list[str]
    status: str
    reply: str | None
    replied_by: str | None
    replied_at: str | None
    doc_gap: bool
    sample: bool = False

    @property
    def ticket(self) -> str:
        """Short reference shown to people, e.g. 'H-0007'."""
        return f"H-{self.id:04d}"

    @property
    def reason_text(self) -> str:
        return REASONS.get(self.reason, self.reason)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)  # creates the tables the first time only
    # Databases made before the "sample" column existed get it added.
    for table in ("handoffs", "questions"):
        columns = [r["name"] for r in con.execute(f"PRAGMA table_info({table})")]
        if "sample" not in columns:
            con.execute(f"ALTER TABLE {table} ADD COLUMN sample INTEGER NOT NULL DEFAULT 0")
    return con


@contextmanager
def _db(path: Path):
    """A connection that commits on success and is always closed afterwards."""
    con = _connect(path)
    try:
        with con:  # commit, or roll back if something fails
            yield con
    finally:
        con.close()


def _to_handoff(row: sqlite3.Row) -> Handoff:
    d = dict(row)
    d["sections"] = json.loads(d["sections"] or "[]")
    d["doc_gap"] = bool(d["doc_gap"])
    d["sample"] = bool(d.get("sample", 0))
    return Handoff(**d)


def create_handoff(question: str, route_to: str, reason: str, *, store: str | None = None,
                   role: str | None = None, session_id: str | None = None, detail: str = "",
                   bot_answer: str = "", sections: list[str] | None = None,
                   path: Path = STORE_PATH) -> Handoff:
    with _db(path) as con:
        cur = con.execute(
            "INSERT INTO handoffs (created_at, session_id, store, role, question, route_to, reason,"
            " detail, bot_answer, sections) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (_now(), session_id, store, role, question, route_to, reason, detail, bot_answer,
             json.dumps(sections or [])),
        )
        new_id = cur.lastrowid
    return get_handoff(new_id, path)


def get_handoff(handoff_id: int, path: Path = STORE_PATH) -> Handoff | None:
    with _db(path) as con:
        row = con.execute("SELECT * FROM handoffs WHERE id = ?", (handoff_id,)).fetchone()
    return _to_handoff(row) if row else None


def list_handoffs(*, store: str | None = None, route_to: str | None = None,
                  status: str | None = None, path: Path = STORE_PATH) -> list[Handoff]:
    """Handoffs, newest first. Leave a filter as None to include everything."""
    sql, params = "SELECT * FROM handoffs WHERE 1=1", []
    for column, value in (("store", store), ("route_to", route_to), ("status", status)):
        if value is not None:
            sql += f" AND {column} = ?"   # column names are fixed above, never user input
            params.append(value)
    with _db(path) as con:
        rows = con.execute(sql + " ORDER BY id DESC", params).fetchall()
    return [_to_handoff(r) for r in rows]


def open_count(path: Path = STORE_PATH) -> int:
    with _db(path) as con:
        return con.execute("SELECT COUNT(*) FROM handoffs WHERE status = ?", (OPEN,)).fetchone()[0]


def reply_to_handoff(handoff_id: int, reply: str, replied_by: str, doc_gap: bool = False,
                     path: Path = STORE_PATH) -> Handoff:
    reply = reply.strip()
    if not reply:
        raise ValueError("A reply can't be empty")
    with _db(path) as con:
        con.execute(
            "UPDATE handoffs SET reply = ?, replied_by = ?, replied_at = ?, status = ?, doc_gap = ?"
            " WHERE id = ?",
            (reply, replied_by, _now(), ANSWERED, int(doc_gap), handoff_id),
        )
    return get_handoff(handoff_id, path)


def log_question(question: str, *, status: str, confidence: str, topic: str | None, reason: str,
                 cited: list[str], handoff_id: int | None, source: str, elapsed_ms: int,
                 store: str | None = None, role: str | None = None, session_id: str | None = None,
                 path: Path = STORE_PATH) -> int:
    with _db(path) as con:
        cur = con.execute(
            "INSERT INTO questions (created_at, session_id, store, role, question, status, confidence,"
            " topic, reason, cited, handoff_id, source, elapsed_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_now(), session_id, store, role, question, status, confidence, topic, reason,
             json.dumps(cited), handoff_id, source, elapsed_ms),
        )
        return cur.lastrowid


def link_question_to_handoff(question_id: int, handoff_id: int, path: Path = STORE_PATH) -> None:
    """Record a handoff made later, e.g. from the 'Ask a manager' button."""
    with _db(path) as con:
        con.execute("UPDATE questions SET handoff_id = ? WHERE id = ?", (handoff_id, question_id))
