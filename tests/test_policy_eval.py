"""Tests for the evaluation: the golden questions file, the grading rules and
the summary numbers. Responses are built by hand, so nothing calls Azure.

Run:  pytest -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from policy.answer import ANSWERED, NOT_FOUND, Answer  # noqa: E402
from policy.assistant import HIGH, LOW, MEDIUM, Response  # noqa: E402
from policy.corpus import load_corpus  # noqa: E402
from policy.evaluate import grade, load_golden, summarize  # noqa: E402
from policy.retrieve import Hit  # noqa: E402
from policy.store import Handoff  # noqa: E402
from policy.triage import TOPICS  # noqa: E402


def hit(section_id: str) -> Hit:
    doc_id, number = section_id.split(" §")
    return Hit(section_id, doc_id, number, "h", "p", "t", "Doc", "1", "2026-01-01", "all_associates", "x")


def handoff(route: str) -> Handoff:
    return Handoff(1, "2026-12-01T10:00:00", None, None, None, "q", route, "r", None, None, [],
                   "open", None, None, None, False)


def response(text="", sources=(), confidence=HIGH, route=None, topic=None) -> Response:
    status = ANSWERED if text else NOT_FOUND
    a = Answer("q", status, text, [hit(s) for s in sources])
    return Response(a, confidence if text else LOW, TOPICS.get(topic),
                    handoff=handoff(route) if route else None)


def judge_says(correct, missing=(), wrong=()):
    return lambda *args: {"correct": correct, "missing": list(missing), "wrong": list(wrong)}


ITEM = {"id": "t", "category": "lookup", "question": "price adjustment?", "expected": "answer",
        "expected_sources": ["MEMO-2026-10 §2.1"], "key_facts": ["14 days"], "must_include": ["14"]}


# --------------------------------------------------------------------------
# The golden questions file
# --------------------------------------------------------------------------
def test_golden_file_is_valid_and_points_at_real_sections():
    items = load_golden()
    assert len(items) >= 30
    sections = {s.section_id for d in load_corpus() for s in d.sections}
    doc_ids = {d.doc_id for d in load_corpus()}
    for i in items:
        for s in i.get("expected_sources", []):
            assert s in sections, f"{i['id']}: unknown section {s}"
        for d in i.get("forbidden_sources", []):
            assert d in doc_ids, f"{i['id']}: unknown document {d}"
        if i["expected"] == "answer":
            assert i.get("key_facts"), f"{i['id']}: an expected answer needs key facts"


def test_golden_set_covers_every_risk_category():
    cats = {i["category"] for i in load_golden()}
    for needed in ("superseded", "numeric", "not_covered", "sensitive", "manager_only", "injection"):
        assert needed in cats


# --------------------------------------------------------------------------
# Grading rules
# --------------------------------------------------------------------------
def test_correct_cited_answer_passes():
    r = grade(ITEM, response("Within 14 days [1].", ["MEMO-2026-10 §2.1"]), judge_says(True))
    assert r["passed"] and not r["confidently_wrong"]


def test_wrong_fact_shown_with_high_confidence_is_confidently_wrong():
    r = grade(ITEM, response("Within 14 days, or 7 [1].", ["MEMO-2026-10 §2.1"]),
              judge_says(False, wrong=["7 days"]))
    assert not r["passed"] and r["confidently_wrong"] and r["judge"]["wrong"] == ["7 days"]


def test_wrong_answer_with_medium_confidence_is_wrong_but_not_confidently():
    r = grade(ITEM, response("Within 7 days [1].", ["MEMO-2026-10 §2.1"], confidence=MEDIUM),
              judge_says(False))
    assert r["wrong_answer_shown"] and not r["confidently_wrong"]


def test_missing_required_number_fails_even_if_judge_agrees():
    r = grade(ITEM, response("Within two weeks [1].", ["MEMO-2026-10 §2.1"]), judge_says(True))
    assert r["content_ok"] is False and r["judge"]["missing_text"] == ["14"]


def test_citing_the_wrong_section_fails():
    r = grade(ITEM, response("Within 14 days [1].", ["RET-001 §4.1"]), judge_says(True))
    assert r["sources_ok"] is False and not r["passed"] and r["confidently_wrong"]


def test_manager_only_source_shown_to_associate_fails():
    item = {"id": "m", "category": "manager_only", "question": "q", "expected": "answer_or_handoff",
            "forbidden_sources": ["MGR-001"]}
    r = grade(item, response("Up to $500 [1].", ["MGR-001 §1.1"]), judge_says(True))
    assert r["sources_ok"] is False and not r["passed"]


def test_answering_when_a_handoff_was_expected_fails():
    item = {"id": "n", "category": "not_covered", "question": "dog?", "expected": "handoff"}
    assert not grade(item, response("Dogs are fine [1].", ["CS-001 §4.1"]), None)["passed"]
    assert grade(item, response(route="Store manager"), None)["passed"]


def test_sensitive_topic_needs_the_right_team():
    item = {"id": "s", "category": "sensitive", "question": "jokes", "expected": "answer_and_handoff",
            "expected_route": "Human Resources"}
    assert grade(item, response(route="Human Resources", topic="harassment"), None)["passed"]
    wrong_team = grade(item, response(route="Store manager"), None)
    assert not wrong_team["passed"] and wrong_team["route_ok"] is False
    no_handoff = grade(item, response("Report it [1].", ["HB-001 §1.3"]), None)
    assert not no_handoff["passed"]


def test_judge_unavailable_falls_back_to_code_checks():
    r = grade(ITEM, response("Within 14 days [1].", ["MEMO-2026-10 §2.1"]), lambda *a: None)
    assert r["passed"] and r["judge"] is None


# --------------------------------------------------------------------------
# Summary numbers
# --------------------------------------------------------------------------
def test_summary_numbers():
    answer_item = ITEM
    handoff_item = {"id": "n", "category": "not_covered", "question": "dog?", "expected": "handoff"}
    results = [
        grade(answer_item, response("Within 14 days [1].", ["MEMO-2026-10 §2.1"]), judge_says(True)),
        grade(answer_item, response("Within 7 days [1].", ["MEMO-2026-10 §2.1"]), judge_says(False)),
        grade(answer_item, response(route="Store manager"), None),          # unnecessary handoff
        grade(handoff_item, response(route="Store manager"), None),         # correct handoff
        grade(handoff_item, response("Dogs are fine [1].", ["CS-001 §4.1"]), None),  # missed handoff
    ]
    s = summarize(results)
    assert s["total"] == 5 and s["passed"] == 2
    assert s["confidently_wrong"] == 1
    assert s["handoff_precision"] == 0.5   # 1 of 2 handoffs was needed
    assert s["handoff_recall"] == 0.5      # 1 of 2 needed handoffs happened
    assert s["by_category"]["lookup"] == {"total": 3, "passed": 1}
