"""Tests for the "not sure, ask a person" logic: sensitive topics, the accuracy
check, confidence levels, handoff tickets and the question log.

Azure is replaced by a fake that replies to the answer step and the checking
step separately, so each test controls exactly what the "models" say.

Run:  pytest -q
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from insights import llm  # noqa: E402
from policy import store as records  # noqa: E402
from policy.answer import ANSWER_SYSTEM_PROMPT  # noqa: E402
from policy.assistant import HIGH, LOW, MEDIUM, ask_a_person, respond  # noqa: E402
from policy.corpus import load_corpus  # noqa: E402
from policy.index import build_index  # noqa: E402
from policy.retrieve import search  # noqa: E402
from policy.triage import HR, LP, STORE_MANAGER, TOPICS, detect_topic  # noqa: E402
from policy.verify import VERIFY_SYSTEM_PROMPT  # noqa: E402

STORE = "Verdi Tampa Westshore"


# --------------------------------------------------------------------------
# Sensitive topic patterns
# --------------------------------------------------------------------------
@pytest.mark.parametrize("question, expected", [
    ("My supervisor keeps making sexist jokes", "harassment"),
    ("I think I'm being retaliated against for reporting", "harassment"),
    ("Can I get paid for the hour I stayed late?", "pay"),
    ("my paycheck is missing hours", "pay"),
    ("I need a schedule accommodation for my disability", "accommodation"),
    ("A customer slipped near register 2, what do I do?", "injury"),
    ("I cut myself on a box cutter", "injury"),
    ("a guy has a knife in menswear", "threat"),
    ("I think someone is shoplifting", "theft"),
])
def test_sensitive_topics_are_detected(question, expected):
    assert detect_topic(question).key == expected


@pytest.mark.parametrize("question", [
    "what shoes can I wear", "do I need non-slip shoes",
    "a customer in a wheelchair needs a fitting room", "the fall markdowns start Tuesday",
    "How long does a customer have to get a price adjustment?", "when are schedules posted",
])
def test_everyday_questions_are_not_flagged(question):
    assert detect_topic(question) is None


def test_routing():
    assert TOPICS["harassment"].route_to == HR and TOPICS["pay"].route_to == HR
    assert TOPICS["threat"].route_to == LP and TOPICS["theft"].route_to == LP
    assert TOPICS["injury"].route_to == STORE_MANAGER
    assert TOPICS["injury"].urgent and TOPICS["threat"].urgent and not TOPICS["pay"].urgent


def test_guidance_cites_real_sections():
    """Every contact line ends with a citation that exists in the documents."""
    cites = {f"{d.short_name} §{s.number}" for d in load_corpus() for s in d.sections}
    for topic in TOPICS.values():
        assert topic.guidance, f"{topic.key} has no guidance"
        cited = topic.guidance[topic.guidance.rindex("(") + 1:-1]
        first = cited.split(",")[0].strip()  # "Loss prevention §2.1, §2.2" -> first one
        assert first in cites, f"{topic.key} cites unknown '{first}'"


# --------------------------------------------------------------------------
# Fixtures: a temporary index and records database, and a fake Azure
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def index_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("idx") / "policy_index.db"
    build_index(path)
    return path


@pytest.fixture
def db(tmp_path):
    return tmp_path / "assistant.db"


@pytest.fixture
def ask(index_path, db):
    """respond() against the test index and records database."""
    def _ask(question, role="associate", **kwargs):
        hits = search(question, role, path=index_path, embed=None)
        return respond(question, role=role, store=STORE, session_id="s1", path=db, hits=hits, **kwargs)
    return _ask


@pytest.fixture
def fake_azure(monkeypatch):
    """Set the answer model's and the checker's replies separately."""
    replies = {"answer": {}, "verify": {"supported": True, "statements": [], "problems": []}}
    calls = []
    monkeypatch.setattr(llm, "is_configured", lambda: True)

    def fake_chat(messages, want_json=False):
        system = messages[0]["content"]
        step = "verify" if system == VERIFY_SYSTEM_PROMPT else "answer"
        assert step == "verify" or system == ANSWER_SYSTEM_PROMPT
        calls.append(step)
        value = replies[step]
        if isinstance(value, Exception):
            raise value
        return value if isinstance(value, str) else json.dumps(value)

    monkeypatch.setattr(llm, "_chat", fake_chat)
    replies["calls"] = calls
    return replies


def answered(text="Customers have 14 days [S1].", confidence="high", topic="none"):
    return {"status": "answered", "answer": text, "cited": ["S1"], "confidence": confidence, "topic": topic}


# --------------------------------------------------------------------------
# Confidence and handoff decisions
# --------------------------------------------------------------------------
def test_confident_checked_answer_has_no_handoff(fake_azure, ask, db):
    fake_azure["answer"] = answered()
    r = ask("How long does a customer have to get a price adjustment?")
    assert r.confidence == HIGH and r.show_answer and r.handoff is None
    assert fake_azure["calls"] == ["answer", "verify"]
    assert records.list_handoffs(path=db) == []


def test_answer_failing_the_check_is_hidden_and_handed_off(fake_azure, ask, db):
    fake_azure["answer"] = answered("A $12 shortage needs a Loss Prevention report [S1].")
    fake_azure["verify"] = {"supported": False, "problems": ["That rule starts at $20"]}
    r = ask("my drawer is $12 short")
    assert r.confidence == LOW and not r.show_answer
    assert r.handoff.reason == "failed_check" and r.handoff.route_to == STORE_MANAGER
    assert "starts at $20" in r.handoff.detail
    assert r.handoff.bot_answer == ""  # the associate was shown nothing


def test_one_failed_statement_fails_the_answer_even_if_overall_says_yes(fake_azure, ask):
    fake_azure["answer"] = answered()
    fake_azure["verify"] = {"supported": True, "problems": [],
                            "statements": [{"statement": "x", "quote": "", "supported": False}]}
    assert ask("price adjustment window").confidence == LOW


def test_check_that_cannot_run_gives_medium_confidence(fake_azure, ask):
    fake_azure["answer"] = answered()
    fake_azure["verify"] = "not json at all"
    r = ask("How long does a customer have to get a price adjustment?")
    assert r.confidence == MEDIUM and r.show_answer and r.handoff is None


def test_model_saying_partly_answered_gives_medium(fake_azure, ask):
    fake_azure["answer"] = answered(confidence="medium")
    assert ask("How long does a customer have to get a price adjustment?").confidence == MEDIUM


def test_not_found_is_handed_to_the_store_manager(fake_azure, ask):
    fake_azure["answer"] = {"status": "not_found", "answer": "", "cited": [], "topic": "none"}
    r = ask("Can I bring my dog to work on Sundays?")
    assert r.confidence == LOW and r.handoff.route_to == STORE_MANAGER
    assert r.handoff.reason == "model_not_found"


def test_sensitive_topic_is_answered_and_also_handed_off(fake_azure, ask):
    fake_azure["answer"] = answered("Report it to HR or the Ethics Line [S1].")
    r = ask("My supervisor keeps making sexist jokes, what can I do?")
    assert r.show_answer and r.topic.key == "harassment"
    assert r.handoff.route_to == HR and r.handoff.reason == "harassment"
    assert "Ethics Line" in r.handoff.bot_answer


def test_model_topic_catches_wording_patterns_miss(fake_azure, ask):
    question = "my team lead keeps standing way too close to me"
    assert detect_topic(question) is None
    fake_azure["answer"] = {"status": "not_found", "answer": "", "cited": [], "topic": "harassment"}
    r = ask(question)
    assert r.topic.key == "harassment" and r.handoff.route_to == HR


def test_urgent_topics_are_marked(fake_azure, ask):
    fake_azure["answer"] = answered("Ask if they are all right [S1].", topic="injury")
    r = ask("A customer slipped near register 2, what do I do?")
    assert r.urgent and r.handoff.route_to == STORE_MANAGER


def test_offline_answer_is_medium_with_no_azure_calls(fake_azure, ask):
    r = ask("Can a customer return a final sale item?", use_llm=False)
    assert r.confidence == MEDIUM and r.show_answer and r.handoff is None
    assert fake_azure["calls"] == []


def test_offline_sensitive_question_still_reaches_a_person(fake_azure, ask):
    r = ask("Can I get paid for the hour I stayed late?", use_llm=False)
    assert r.handoff.route_to == HR


def test_ask_a_manager_button(fake_azure, ask, db):
    fake_azure["answer"] = answered()
    r = ask("How long does a customer have to get a price adjustment?")
    h = ask_a_person(r, store=STORE, session_id="s1", path=db)
    assert h.reason == "associate_asked" and r.handoff == h
    assert h.bot_answer.startswith("Customers have 14 days")


# --------------------------------------------------------------------------
# Records: tickets, replies and the question log
# --------------------------------------------------------------------------
def test_reply_reaches_the_ticket(fake_azure, ask, db):
    fake_azure["answer"] = {"status": "not_found", "answer": "", "cited": [], "topic": "none"}
    h = ask("Can I bring my dog to work on Sundays?").handoff
    assert h.ticket == "H-0001" and records.open_count(db) == 1
    records.reply_to_handoff(h.id, "Only service animals, sorry!", "Store manager", doc_gap=True, path=db)
    h = records.get_handoff(h.id, db)
    assert h.status == records.ANSWERED and h.reply.startswith("Only service") and h.doc_gap
    assert records.open_count(db) == 0
    with pytest.raises(ValueError):
        records.reply_to_handoff(h.id, "   ", "Store manager", path=db)


def test_inbox_filters(db):
    records.create_handoff("q1", HR, "pay", store="A", path=db)
    records.create_handoff("q2", LP, "theft", store="B", path=db)
    records.create_handoff("q3", HR, "harassment", store="B", path=db)
    assert [h.question for h in records.list_handoffs(store="B", path=db)] == ["q3", "q2"]
    assert [h.question for h in records.list_handoffs(route_to=HR, path=db)] == ["q3", "q1"]
    assert records.list_handoffs(status=records.ANSWERED, path=db) == []


def test_every_question_is_logged(fake_azure, ask, db):
    fake_azure["answer"] = answered()
    ask("How long does a customer have to get a price adjustment?")
    fake_azure["answer"] = {"status": "not_found", "answer": "", "cited": [], "topic": "none"}
    ask("Can I bring my dog to work on Sundays?")
    import sqlite3
    con = sqlite3.connect(db)
    rows = con.execute("SELECT confidence, handoff_id IS NOT NULL, store FROM questions ORDER BY id").fetchall()
    con.close()
    assert rows == [(HIGH, 0, STORE), (LOW, 1, STORE)]
