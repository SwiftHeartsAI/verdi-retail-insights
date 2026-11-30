"""
Safety layer: makes sure only read-only SELECT queries ever reach the data.

Defence in depth, so no single check has to be perfect:
  1. validate_sql()  - text rules: one statement, SELECT/WITH only, no
                       write or admin keywords, no comments.
  2. Read-only open  - the database file is opened in read-only mode and
                       with PRAGMA query_only, so writes fail at the engine.
  3. Authorizer      - SQLite asks us before every operation; we allow
                       only reads and functions, and deny everything else.
  4. Row limit       - results are capped (MAX_ROWS).
  5. Time limit      - long-running queries are cancelled (TIMEOUT_SECONDS).
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

MAX_ROWS = 500
TIMEOUT_SECONDS = 5.0

# Words that must never appear in a query (checked outside string literals)
FORBIDDEN = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE",
    "TRUNCATE", "ATTACH", "DETACH", "PRAGMA", "VACUUM", "REINDEX",
    "ANALYZE", "GRANT", "REVOKE", "BEGIN", "COMMIT", "ROLLBACK",
    "SAVEPOINT", "RELEASE", "UPSERT", "LOAD_EXTENSION",
}


class UnsafeQueryError(ValueError):
    """Raised when a query breaks one of the safety rules."""


@dataclass
class QueryResult:
    df: pd.DataFrame
    truncated: bool  # True if more than MAX_ROWS rows existed


def _strip_string_literals(sql: str) -> str:
    """Blank out '...' and "..." so words inside text values are not scanned."""
    return re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "''", sql)


def validate_sql(sql: str) -> str:
    """Return a cleaned query if it is a single read-only SELECT, else raise."""
    if not sql or not sql.strip():
        raise UnsafeQueryError("The query is empty.")

    cleaned = sql.strip().rstrip(";").strip()
    scan = _strip_string_literals(cleaned)

    if "--" in scan or "/*" in scan:
        raise UnsafeQueryError("Comments are not allowed in queries.")
    if ";" in scan:
        raise UnsafeQueryError("Only one statement is allowed.")
    if not re.match(r"^(SELECT|WITH)\b", scan, re.IGNORECASE):
        raise UnsafeQueryError("Only SELECT queries are allowed.")

    words = set(re.findall(r"[A-Za-z_]+", scan.upper()))
    bad = words & FORBIDDEN
    if bad:
        raise UnsafeQueryError(f"Blocked keyword(s): {', '.join(sorted(bad))}.")
    return cleaned


# SQLite authorizer: allow only what a read-only query needs
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),  # WITH RECURSIVE
}


def _authorizer(action, *_args):
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def connect_read_only(db_path: Path) -> sqlite3.Connection:
    """Open the database so that it physically cannot be modified."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.execute("PRAGMA query_only = ON")
    con.set_authorizer(_authorizer)
    return con


def run_safe_query(sql: str, db_path: Path) -> QueryResult:
    """Validate, then run the query read-only with row and time limits."""
    cleaned = validate_sql(sql)
    # Fetch one extra row so we can tell the user if results were cut off
    limited = f"SELECT * FROM ({cleaned}) LIMIT {MAX_ROWS + 1}"

    con = connect_read_only(db_path)
    deadline = time.monotonic() + TIMEOUT_SECONDS
    # Called every 10k SQLite steps; a non-zero return cancels the query
    con.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    try:
        df = pd.read_sql_query(limited, con)
    except Exception as exc:
        if time.monotonic() > deadline:
            raise TimeoutError(f"Query took longer than {TIMEOUT_SECONDS:.0f} seconds.") from exc
        raise
    finally:
        con.close()

    truncated = len(df) > MAX_ROWS
    return QueryResult(df=df.head(MAX_ROWS), truncated=truncated)
