"""Tests for the usage reports and the sample activity behind the demo.

Run:  pytest -q
"""

import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from policy import sample_activity as sample  # noqa: E402
from policy import store as records  # noqa: E402
from policy import usage  # noqa: E402
from policy.corpus import load_corpus  # noqa: E402
from policy.triage import HR, STORE_MANAGER  # noqa: E402

NOW = datetime(2026, 12, 1, 15, 0, 0)
STORES = ["Store A", "Store B"]


@pytest.fixture
def db(tmp_path):
    return tmp_path / "assistant.db"


def log(db, question, *, when=NOW, store="Store A", confidence="high", cited=("Returns policy §1.1",),
        handoff=None, sample_row=False):
    """Log one real (non-sample) question, optionally with a handoff."""
    handoff_id = None
    if handoff:
        handoff_id = records.create_handoff(question, handoff, "model_not_found", store=store, path=db).id
    qid = records.log_question(question, status="answered" if cited else "not_found",
                               confidence=confidence, topic=None, reason="", cited=list(cited),
                               handoff_id=handoff_id, source="Azure OpenAI", elapsed_ms=2000,
                               store=store, path=db)
    with records._db(db) as con:
        con.execute("UPDATE questions SET created_at = ? WHERE id = ?", (when.isoformat(), qid))
    return qid


# --------------------------------------------------------------------------
# Sample activity
# --------------------------------------------------------------------------
def test_sample_citations_are_real_sections():
    real = set()
    for d in load_corpus():
        for s in d.sections:
            real.add(f"{d.short_name}, introduction" if s.number == "0" else f"{d.short_name} §{s.number}")
    for details, _ in sample._scenarios():
        for c in details["cited"] + details.get("searched", []):
            assert c in real, f"sample cites unknown section {c}"


def test_sample_is_labelled_repeatable_and_removable(db):
    log(db, "a real question")
    counts = sample.add_sample_activity(db, now=NOW, stores=STORES)
    assert counts["questions"] == 28 * 15 and sample.has_sample_activity(db)

    df = usage.load_questions(db)
    assert (df[df["sample"] == 1]["source"] == sample.SAMPLE_SOURCE).all()
    assert len(usage.load_questions(db, include_sample=False)) == 1

    # Same seed, same sample: the demo looks the same every time.
    other = db.parent / "other.db"
    sample.add_sample_activity(other, now=NOW, stores=STORES)
    assert usage.load_questions(other)["question"].tolist() == df[df["sample"] == 1]["question"].tolist()

    sample.remove_sample_activity(db)
    left = usage.load_questions(db)
    assert left["question"].tolist() == ["a real question"]
    assert records.list_handoffs(path=db) == [] and not sample.has_sample_activity(db)


def test_sample_keeps_recent_handoffs_open_and_never_dates_the_future(db):
    sample.add_sample_activity(db, now=NOW, stores=STORES)
    handoffs = records.list_handoffs(path=db)
    for h in handoffs:
        created = datetime.fromisoformat(h.created_at)
        assert created < NOW
        assert (h.status == records.OPEN) == (NOW - created <= timedelta(hours=48))
        if h.status == records.ANSWERED:
            assert h.reply and h.replied_by == h.route_to
    assert any(h.status == records.OPEN for h in handoffs)
    assert any(h.doc_gap for h in handoffs)


def test_old_database_gets_the_sample_column(db):
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE questions (id INTEGER PRIMARY KEY, created_at TEXT, question TEXT)")
    con.commit()
    con.close()
    records.open_count(db)  # any call opens the database and upgrades it
    con = sqlite3.connect(db)
    assert "sample" in [r[1] for r in con.execute("PRAGMA table_info(questions)")]
    con.close()


# --------------------------------------------------------------------------
# Usage numbers
# --------------------------------------------------------------------------
def test_summary_and_filters(db):
    log(db, "q1")
    log(db, "q2", store="Store B", confidence="low", cited=(), handoff=STORE_MANAGER)
    log(db, "old", when=NOW - timedelta(days=40))
    s = usage.summary(usage.load_questions(db, days=28, now=NOW))
    assert s["questions"] == 2 and s["handed_off"] == 1 and s["open_handoffs"] == 1
    assert s["answered_alone_rate"] == 0.5
    assert usage.summary(usage.load_questions(db, store="Store B", now=NOW))["questions"] == 1
    assert usage.summary(usage.load_questions(db, now=NOW))["questions"] == 3


def test_empty_log_gives_empty_reports(db):
    df = usage.load_questions(db)
    assert df.empty and usage.summary(df)["questions"] == 0
    for fn in (usage.daily_counts, usage.topics, usage.handoff_reasons, usage.unanswered,
               usage.flagged_gaps, usage.most_cited, usage.by_store):
        assert fn(df).empty


def test_daily_counts_fill_missing_days_with_zero(db):
    log(db, "monday", when=datetime(2026, 11, 30, 10))
    log(db, "wednesday", when=datetime(2026, 12, 2, 10), confidence="low", cited=(), handoff=HR)
    daily = usage.daily_counts(usage.load_questions(db))
    assert len(daily) == 6  # 3 days x 2 outcomes
    tuesday = daily[daily["date"] == "2026-12-01"]
    assert tuesday["questions"].sum() == 0


def test_topics_use_the_first_cited_document(db):
    log(db, "a", cited=("Returns policy §4.2", "Policy update memo §2.1"))
    log(db, "b", cited=("Opening and closing, introduction",))
    log(db, "c", confidence="low", cited=(), handoff=STORE_MANAGER)
    tp = dict(usage.topics(usage.load_questions(db)).values)
    assert tp == {"Returns policy": 1, "Opening and closing": 1, "Not covered by a policy": 1}


def test_unanswered_groups_repeats_and_shows_flagged_gaps(db):
    for store in ("Store A", "Store B", "Store A"):
        log(db, "Where do we park?", store=store, confidence="low", cited=(), handoff=STORE_MANAGER)
    log(db, "Dog at work?", confidence="low", cited=(), handoff=STORE_MANAGER)
    first = records.list_handoffs(path=db)[-1]  # oldest "park" handoff
    records.reply_to_handoff(first.id, "By the corral", "Store manager", doc_gap=True, path=db)

    un = usage.unanswered(usage.load_questions(db))
    top = un.iloc[0]
    assert top["question"] == "Where do we park?" and top["times_asked"] == 3 and top["stores"] == 2
    assert bool(top["flagged_gap"])
    gaps = usage.flagged_gaps(usage.load_questions(db))
    assert gaps.to_dict("records") == [{"question": "Where do we park?", "times_flagged": 1}]


def test_by_store_handoff_rate(db):
    log(db, "a")
    log(db, "b", confidence="low", cited=(), handoff=STORE_MANAGER)
    log(db, "c", store="Store B")
    rows = {r["store"]: r for r in usage.by_store(usage.load_questions(db)).to_dict("records")}
    assert rows["Store A"]["handoff_rate"] == 50 and rows["Store A"]["open_handoffs"] == 1
    assert rows["Store B"]["handoff_rate"] == 0
