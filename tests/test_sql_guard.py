"""Tests proving the safety layer blocks anything that is not a read-only SELECT.

Run:  pytest -q
"""

import sqlite3
import sys
from pathlib import Path

import pytest

# Add the repo root to Python's import path so "import insights" works.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from insights import DB_PATH  # noqa: E402
from insights.demo_answers import EXAMPLE_QUESTIONS, get_demo_answer  # noqa: E402
from insights.schema import get_schema_context  # noqa: E402
from insights.sql_guard import (  # noqa: E402
    MAX_ROWS,
    UnsafeQueryError,
    connect_read_only,
    run_safe_query,
    validate_sql,
)

# Marker for tests that need the real database; they are skipped if it's missing.
# (The text-check tests above them don't need it.)
needs_db = pytest.mark.skipif(not DB_PATH.exists(), reason="run generate_data.py first")


# parametrize runs the same test once for each query in the list, so each
# attack shows up as its own pass/fail line.
@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE sales",                                       # delete a table
        "DELETE FROM sales",                                      # delete rows
        "UPDATE products SET ticket_price = 0",                   # change data
        "INSERT INTO stores VALUES (99, 'x', 'x', 'x', 1, '2020-01-01')",  # add data
        "SELECT * FROM sales; DROP TABLE sales",                  # hidden second statement
        "PRAGMA table_info(sales)",                               # admin command
        "ATTACH DATABASE 'other.db' AS other",                    # open another file
        "SELECT * FROM sales -- sneaky comment",                  # line comment
        "SELECT * FROM sales /* comment */",                      # block comment
        "WITH x AS (SELECT 1) DELETE FROM sales",                 # starts with WITH, then writes
        "",                                                       # empty
        "   ",                                                    # only spaces
    ],
)
def test_unsafe_queries_are_rejected(sql):
    # pytest.raises passes only if the code inside raises that error.
    with pytest.raises(UnsafeQueryError):
        validate_sql(sql)


def test_plain_select_is_allowed():
    # A normal query passes, and the trailing semicolon is removed.
    assert validate_sql("SELECT 1;") == "SELECT 1"


def test_keywords_inside_text_values_are_fine():
    # 'Update' inside a string literal is data, not a command
    validate_sql("SELECT * FROM products WHERE product_name = 'Drop Update Tee'")


@needs_db
def test_connection_cannot_write_even_if_checks_were_bypassed():
    # Skip validate_sql entirely and send a DELETE straight to the connection:
    # the read-only connection itself must refuse it.
    con = connect_read_only(DB_PATH)
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM sales")
    con.close()


@needs_db
def test_row_limit_is_enforced():
    # The sales table has ~486k rows; only MAX_ROWS come back, flagged as cut off.
    result = run_safe_query("SELECT * FROM sales", DB_PATH)
    assert len(result.df) == MAX_ROWS
    assert result.truncated


@needs_db
@pytest.mark.parametrize("question", EXAMPLE_QUESTIONS)
def test_demo_questions_run_and_summarise(question):
    # Every pre-written demo query passes the safety layer, returns rows, and
    # its summary function produces a real sentence (so the demo can't break).
    ctx = get_schema_context(DB_PATH)
    answer = get_demo_answer(question, ctx["max_date"])
    result = run_safe_query(answer["sql"], DB_PATH)
    assert not result.df.empty
    assert len(answer["summarise"](result.df)) > 20
