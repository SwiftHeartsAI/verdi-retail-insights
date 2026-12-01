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

Why so many layers? The SQL is written by a language model, so we treat it
like untrusted user input. Layer 1 alone could be fooled by a clever query;
layers 2 and 3 are enforced by SQLite itself, so even a query that slipped
past the text check still could not change anything.
"""

# Lets us write type hints like "str | None" on older Python versions too.
from __future__ import annotations

import re  # regular expressions, used for the text checks
import sqlite3  # Python's built-in SQLite driver
import time  # used for the query time limit
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

# Limits shown to the user in the sidebar and enforced in run_safe_query().
MAX_ROWS = 500
TIMEOUT_SECONDS = 5.0

# Words that must never appear in a query (checked outside string literals).
# A set gives fast "is this word in here?" lookups.
# Note: REPLACE also blocks SQLite's harmless replace() text function. That
# false positive is accepted on purpose: it is safer to over-block.
FORBIDDEN = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE",
    "TRUNCATE", "ATTACH", "DETACH", "PRAGMA", "VACUUM", "REINDEX",
    "ANALYZE", "GRANT", "REVOKE", "BEGIN", "COMMIT", "ROLLBACK",
    "SAVEPOINT", "RELEASE", "UPSERT", "LOAD_EXTENSION",
}


class UnsafeQueryError(ValueError):
    """Raised when a query breaks one of the safety rules.

    It is its own exception type so the pipeline can tell "unsafe, refuse it"
    apart from "safe but broken, let the model try to fix it".
    """


@dataclass
class QueryResult:
    """What run_safe_query() hands back: the rows plus a cut-off flag."""

    df: pd.DataFrame
    truncated: bool  # True if more than MAX_ROWS rows existed


def _strip_string_literals(sql: str) -> str:
    """Blank out '...' and "..." so words inside text values are not scanned.

    Example: WHERE name = 'Drop Update Tee' becomes WHERE name = ''
    so the words DROP and UPDATE inside the product name don't trigger the
    keyword check. The regex also handles SQL's doubled-quote escape ('').
    """
    return re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "''", sql)


def validate_sql(sql: str) -> str:
    """Return a cleaned query if it is a single read-only SELECT, else raise."""
    # Rule: there must be something to run.
    if not sql or not sql.strip():
        raise UnsafeQueryError("The query is empty.")

    # Remove surrounding spaces and one trailing semicolon (models often add one).
    cleaned = sql.strip().rstrip(";").strip()
    # Check a copy with text values blanked out, but return the real query.
    scan = _strip_string_literals(cleaned)

    # Rule: no comments. Comments can hide parts of a query from a reader.
    if "--" in scan or "/*" in scan:
        raise UnsafeQueryError("Comments are not allowed in queries.")
    # Rule: one statement only. A ';' left over means a second statement,
    # e.g. "SELECT ...; DROP TABLE sales".
    if ";" in scan:
        raise UnsafeQueryError("Only one statement is allowed.")
    # Rule: must start with SELECT or WITH (WITH is for CTEs, i.e. named
    # sub-queries). \b means "whole word", so "SELECTED" would not match.
    if not re.match(r"^(SELECT|WITH)\b", scan, re.IGNORECASE):
        raise UnsafeQueryError("Only SELECT queries are allowed.")

    # Rule: no write or admin keywords anywhere. Split the query into words,
    # upper-case them, and intersect (&) with the forbidden set. This also
    # catches "WITH x AS (...) DELETE ...", which starts with WITH.
    words = set(re.findall(r"[A-Za-z_]+", scan.upper()))
    bad = words & FORBIDDEN
    if bad:
        raise UnsafeQueryError(f"Blocked keyword(s): {', '.join(sorted(bad))}.")
    return cleaned


# SQLite authorizer: allow only what a read-only query needs.
# SQLite calls the authorizer for every action while it prepares a query
# (read a column, call a function, write a row...). Anything not listed here
# is denied, so this is an allow-list, not a block-list.
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,    # running a SELECT
    sqlite3.SQLITE_READ,      # reading a column of a table
    sqlite3.SQLITE_FUNCTION,  # calling functions like SUM(), strftime()
    # WITH RECURSIVE. getattr with a fallback because older Python versions
    # don't define this constant (33 is its value in SQLite).
    getattr(sqlite3, "SQLITE_RECURSIVE", 33),
}


def _authorizer(action, *_args):
    """Called by SQLite for each action; the extra arguments (table and
    column names etc.) are not needed, so they are collected into *_args."""
    return sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY


def connect_read_only(db_path: Path) -> sqlite3.Connection:
    """Open the database so that it physically cannot be modified."""
    # "file:...?mode=ro" with uri=True asks SQLite to open the file read-only.
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    # A second lock: this connection refuses any statement that writes.
    # This must run BEFORE the authorizer is set, because the authorizer
    # would deny this PRAGMA.
    con.execute("PRAGMA query_only = ON")
    # Third lock: from now on SQLite checks every action with _authorizer.
    con.set_authorizer(_authorizer)
    return con


def run_safe_query(sql: str, db_path: Path) -> QueryResult:
    """Validate, then run the query read-only with row and time limits."""
    # Layer 1: text rules. Raises UnsafeQueryError if the query is not allowed.
    cleaned = validate_sql(sql)
    # Layer 4: wrap the query so it can never return more than MAX_ROWS + 1
    # rows. We fetch one extra row so we can tell the user if results were cut off.
    limited = f"SELECT * FROM ({cleaned}) LIMIT {MAX_ROWS + 1}"

    # Layers 2 and 3: read-only connection with the authorizer.
    con = connect_read_only(db_path)
    # Layer 5: time limit. SQLite calls the progress handler every 10,000
    # internal steps; if it returns a non-zero value, SQLite stops the query
    # (raising an "interrupted" error). Ours returns 1 once the deadline passes.
    deadline = time.monotonic() + TIMEOUT_SECONDS
    con.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    try:
        # pandas runs the query and puts the rows in a DataFrame (a table).
        df = pd.read_sql_query(limited, con)
    except Exception as exc:
        # If we are past the deadline, the error was our time limit, so give
        # it a clearer type and message. "from exc" keeps the original error
        # attached for debugging.
        if time.monotonic() > deadline:
            raise TimeoutError(f"Query took longer than {TIMEOUT_SECONDS:.0f} seconds.") from exc
        # Otherwise it's a normal SQL error (e.g. a wrong column name):
        # pass it on so the pipeline can ask the model to fix it.
        raise
    finally:
        # Always close the connection, whether the query worked or not.
        con.close()

    # If we got the extra row, there were more than MAX_ROWS results.
    truncated = len(df) > MAX_ROWS
    # Return at most MAX_ROWS rows (drops the extra "check" row).
    return QueryResult(df=df.head(MAX_ROWS), truncated=truncated)
