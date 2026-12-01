"""Tests for the full question -> answer flow, with Azure OpenAI replaced by a
fake so they run offline and prove how the app reacts to model output.

Run:  pytest -q
"""

import sys
from pathlib import Path

import pytest

# Add the repo root to Python's import path so "import insights" works when
# pytest is run from any folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# "noqa: E402" tells the linter that imports below code are intentional here.
from insights import DB_PATH, llm, pipeline  # noqa: E402
from insights.demo_answers import EXAMPLE_QUESTIONS  # noqa: E402
from insights.schema import get_schema_context  # noqa: E402

# Applies to every test in this file: skip them if the database isn't built yet.
pytestmark = pytest.mark.skipif(not DB_PATH.exists(), reason="run generate_data.py first")


# A fixture is set-up code pytest runs for any test that names it as an argument.
@pytest.fixture
def schema():
    return get_schema_context(DB_PATH)


@pytest.fixture
def fake_ai(monkeypatch):
    """Pretend Azure is configured; tests set the SQL the 'model' returns."""
    # monkeypatch swaps functions for the length of one test and puts the
    # originals back afterwards. Here the real Azure calls are replaced with
    # stand-ins, so no network or key is needed.
    replies = []
    monkeypatch.setattr(llm, "is_configured", lambda: True)
    # Each call to the fake model returns the next SQL string from `replies`.
    monkeypatch.setattr(llm, "question_to_sql",
                        lambda *a, **k: {"sql": replies.pop(0), "note": ""})
    monkeypatch.setattr(llm, "summarise_result", lambda q, df: "Fake summary.")
    # The test receives the list and fills it with what the "model" should say.
    return replies


def test_model_writing_a_delete_is_blocked(fake_ai, schema):
    # The "model" tries to delete data: it must be refused and nothing run.
    fake_ai.append("DELETE FROM sales")
    out = pipeline.answer_question("delete all sales", schema, DB_PATH, use_demo=False)
    assert out["refused"] and "Blocked" in out["error"]
    assert out["df"] is None


def test_model_declining_is_shown_politely(fake_ai, schema):
    # Empty SQL = the model says the data can't answer this question.
    fake_ai.append("")
    out = pipeline.answer_question("what's the weather?", schema, DB_PATH, use_demo=False)
    assert out["refused"] and out["error"]


def test_broken_query_gets_one_self_correction(fake_ai, schema):
    # First reply has a wrong column; the second (the "fix") is correct.
    # The pipeline should retry once and succeed.
    fake_ai.extend(["SELECT no_such_column FROM sales", "SELECT COUNT(*) AS n FROM stores"])
    out = pipeline.answer_question("how many stores?", schema, DB_PATH, use_demo=False)
    assert not out["error"]
    assert int(out["df"].iloc[0]["n"]) == 10


def test_azure_outage_falls_back_to_demo_answer(monkeypatch, schema):
    # Azure looks configured but every call fails, like losing wifi mid-demo.
    monkeypatch.setattr(llm, "is_configured", lambda: True)

    def boom(*a, **k):
        raise ConnectionError("no wifi")

    monkeypatch.setattr(llm, "question_to_sql", boom)
    # For an example question, the pre-written answer should be used instead.
    out = pipeline.answer_question(EXAMPLE_QUESTIONS[0], schema, DB_PATH, use_demo=False)
    assert out["fell_back"] and not out["error"] and not out["df"].empty
