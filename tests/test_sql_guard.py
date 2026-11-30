"""Tests proving the safety layer blocks anything that is not a read-only SELECT.

Run:  pytest -q
"""

import sqlite3
import sys
from pathlib import Path

import pytest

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

needs_db = pytest.mark.skipif(not DB_PATH.exists(), reason="run generate_data.py first")


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE sales",
        "DELETE FROM sales",
        "UPDATE products SET ticket_price = 0",
        "INSERT INTO stores VALUES (99, 'x', 'x', 'x', 1, '2020-01-01')",
        "SELECT * FROM sales; DROP TABLE sales",
        "PRAGMA table_info(sales)",
        "ATTACH DATABASE 'other.db' AS other",
        "SELECT * FROM sales -- sneaky comment",
        "SELECT * FROM sales /* comment */",
        "WITH x AS (SELECT 1) DELETE FROM sales",
        "",
        "   ",
    ],
)
def test_unsafe_queries_are_rejected(sql):
    with pytest.raises(UnsafeQueryError):
        validate_sql(sql)


def test_plain_select_is_allowed():
    assert validate_sql("SELECT 1;") == "SELECT 1"


def test_keywords_inside_text_values_are_fine():
    # 'Update' inside a string literal is data, not a command
    validate_sql("SELECT * FROM products WHERE product_name = 'Drop Update Tee'")


@needs_db
def test_connection_cannot_write_even_if_checks_were_bypassed():
    con = connect_read_only(DB_PATH)
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM sales")
    con.close()


@needs_db
def test_row_limit_is_enforced():
    result = run_safe_query("SELECT * FROM sales", DB_PATH)
    assert len(result.df) == MAX_ROWS
    assert result.truncated


@needs_db
@pytest.mark.parametrize("question", EXAMPLE_QUESTIONS)
def test_demo_questions_run_and_summarise(question):
    ctx = get_schema_context(DB_PATH)
    answer = get_demo_answer(question, ctx["max_date"])
    result = run_safe_query(answer["sql"], DB_PATH)
    assert not result.df.empty
    assert len(answer["summarise"](result.df)) > 20
