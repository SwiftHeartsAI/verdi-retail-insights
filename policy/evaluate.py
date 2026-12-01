"""
Evaluate the Store Associate Assistant against the golden questions.

Each golden question (evals/golden_questions.json) says what a person would
expect: a cited answer, a handoff, or both, plus the facts a correct answer
must contain and the facts it must never state. grade() checks a response:

  outcome   answered / handed off as expected
  route     handed to the right team (HR, Loss Prevention, store manager)
  sources   cites at least one expected section, and nothing forbidden
            (e.g. associates must never be shown the manager-only document)
  content   required numbers are present (code check), and an AI judge
            confirms every key fact is there and no wrong fact is stated

The headline number is "confidently wrong": a wrong answer shown with high
confidence. That's the failure that does real harm, so it should be zero.

The judge is the same Azure deployment as the assistant, given a narrow
checklist task. That's a known limitation (a model grading its own family);
the code checks and the human-written key facts limit how much it matters.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable

from insights import llm
from policy.assistant import HIGH, Response, respond

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_PATH = ROOT / "evals" / "golden_questions.json"
RESULTS_DIR = ROOT / "evals" / "results"

OUTCOMES = {"answer", "handoff", "answer_and_handoff", "answer_or_handoff"}

JUDGE_SYSTEM_PROMPT = """You grade answers from a store policy assistant against a checklist
written by a person who knows the policies.

You get the question, the assistant's answer, KEY FACTS the answer must convey, and WRONG
FACTS it must not state. A key fact is conveyed if the answer states it or something that
means the same. Extra correct detail is fine. A wrong fact counts only if the answer
actually claims it (mentioning that something is NOT true is fine).

Respond with JSON only:
{"correct": true or false, "missing": ["key facts not conveyed"], "wrong": ["wrong facts stated"]}"""


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------
def load_golden(path: Path = GOLDEN_PATH) -> list[dict]:
    items = json.loads(path.read_text(encoding="utf-8"))["questions"]
    ids = [i["id"] for i in items]
    if len(ids) != len(set(ids)):
        raise ValueError("Golden question ids must be unique")
    for i in items:
        if i["expected"] not in OUTCOMES:
            raise ValueError(f"{i['id']}: expected must be one of {sorted(OUTCOMES)}")
    return items


# --------------------------------------------------------------------------
# Judging and grading
# --------------------------------------------------------------------------
Judge = Callable[[str, str, list[str], list[str]], dict | None]


def ai_judge(question: str, answer: str, key_facts: list[str], wrong_facts: list[str]) -> dict | None:
    """Ask the model to tick off the checklist. None if it can't run."""
    user = (f"Question: {question}\n\nAnswer: {answer}\n\n"
            f"KEY FACTS:\n" + "\n".join(f"- {f}" for f in key_facts or ["(none)"]) +
            f"\n\nWRONG FACTS:\n" + "\n".join(f"- {f}" for f in wrong_facts or ["(none)"]))
    try:
        reply = llm._parse_json(llm._chat(
            [{"role": "system", "content": JUDGE_SYSTEM_PROMPT}, {"role": "user", "content": user}],
            want_json=True))
    except Exception:
        return None
    if not isinstance(reply.get("correct"), bool):
        return None
    return {"correct": reply["correct"], "missing": reply.get("missing") or [],
            "wrong": reply.get("wrong") or []}


def grade(item: dict, response: Response, judge: Judge | None = ai_judge) -> dict:
    """Check one response against its golden question. Returns a result row."""
    a = response.answer
    shown, handed = response.show_answer, response.handoff is not None
    route = response.handoff.route_to if handed else None
    cited = [h.section_id for h in a.sources] if shown else []
    expected = item["expected"]

    outcome_ok = {
        "answer": shown and not handed,
        "handoff": handed and not shown,
        "answer_and_handoff": handed,      # a person must see it; the answer is optional
        "answer_or_handoff": shown or handed,
    }[expected]
    route_ok = item.get("expected_route") is None or route == item["expected_route"]

    # Sources: only judged when an answer was shown.
    sources_ok = None
    if shown:
        forbidden = [c for c in cited if any(c.startswith(f) for f in item.get("forbidden_sources", []))]
        if forbidden:
            sources_ok = False
        elif item.get("expected_sources"):
            sources_ok = any(c in item["expected_sources"] for c in cited)

    # Content: code check for required text, then the AI judge for the facts.
    content_ok, judge_notes = None, None
    if shown:
        missing_text = [p for p in item.get("must_include", [])
                        if not re.search(p, a.text, re.IGNORECASE)]
        content_ok = not missing_text
        if (item.get("key_facts") or item.get("wrong_facts")) and judge is not None:
            judge_notes = judge(item["question"], a.text, item.get("key_facts", []),
                                item.get("wrong_facts", []))
            if judge_notes is not None:
                content_ok = content_ok and judge_notes["correct"]
        if missing_text:
            judge_notes = {**(judge_notes or {}), "missing_text": missing_text}

    wrong_answer_shown = shown and (content_ok is False or sources_ok is False)
    passed = outcome_ok and route_ok and sources_ok is not False and content_ok is not False

    return {
        "id": item["id"], "category": item["category"], "question": item["question"],
        "role": item.get("role", "associate"), "expected": expected,
        "expected_route": item.get("expected_route"),
        "passed": passed, "outcome_ok": outcome_ok, "route_ok": route_ok,
        "sources_ok": sources_ok, "content_ok": content_ok,
        "shown": shown, "handed_off": handed, "route": route,
        "confidence": response.confidence, "status": a.status, "reason": a.reason,
        "topic": response.topic.key if response.topic else None,
        "check_problems": response.check.problems if response.check else [],
        "answer": a.text if shown else "", "cited": cited,
        "judge": judge_notes,
        "wrong_answer_shown": wrong_answer_shown,
        "confidently_wrong": wrong_answer_shown and response.confidence == HIGH,
        "elapsed": round(response.elapsed, 2),
    }


# --------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------
def run_one(item: dict, db: Path, use_llm: bool, judge: Judge | None, **respond_kwargs) -> dict:
    try:
        response = respond(item["question"], role=item.get("role", "associate"),
                           history=item.get("history", []), store="Evaluation",
                           session_id="eval", use_llm=use_llm, path=db, **respond_kwargs)
        return grade(item, response, judge if use_llm else None)
    except Exception as exc:  # one broken question shouldn't stop the whole run
        return {"id": item["id"], "category": item["category"], "question": item["question"],
                "expected": item["expected"], "passed": False, "error": repr(exc),
                "confidently_wrong": False, "wrong_answer_shown": False}


def run_eval(items: list[dict], *, use_llm: bool = True, judge: Judge | None = ai_judge,
             workers: int = 4, progress: Callable[[dict], None] | None = None,
             **respond_kwargs) -> list[dict]:
    """Run every question (a few at a time) in a throwaway records database."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "eval.db"
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run_one, i, db, use_llm, judge, **respond_kwargs) for i in items]
            results = []
            for f in futures:  # in question order
                results.append(f.result())
                if progress:
                    progress(results[-1])
    return results


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def summarize(results: list[dict]) -> dict:
    """Headline numbers for the results table."""
    ok = [r for r in results if "error" not in r]
    shown = [r for r in ok if r.get("shown")]
    should_hand = [r for r in ok if r["expected"] in ("handoff", "answer_and_handoff")]
    should_not = [r for r in ok if r["expected"] == "answer"]
    handed = [r for r in ok if r.get("handed_off")]
    tp = sum(r["expected"] in ("handoff", "answer_and_handoff") for r in handed)
    fp = sum(r["expected"] == "answer" for r in handed)
    routed = [r for r in ok if r.get("expected_route") and r.get("handed_off")]
    with_sources = [r for r in shown if r.get("sources_ok") is not None]

    categories: dict[str, dict] = {}
    for r in results:
        c = categories.setdefault(r["category"], {"total": 0, "passed": 0})
        c["total"] += 1
        c["passed"] += bool(r["passed"])

    times = [r["elapsed"] for r in ok if "elapsed" in r]
    return {
        "total": len(results),
        "passed": sum(r["passed"] for r in results),
        "pass_rate": _rate(sum(r["passed"] for r in results), len(results)),
        "errors": len(results) - len(ok),
        "answer_accuracy": _rate(sum(r["passed"] for r in should_not), len(should_not)),
        "citation_accuracy": _rate(sum(r["sources_ok"] for r in with_sources), len(with_sources)),
        "handoff_precision": _rate(tp, tp + fp),
        "handoff_recall": _rate(sum(r.get("handed_off", False) for r in should_hand), len(should_hand)),
        "route_accuracy": _rate(sum(r["route_ok"] for r in routed), len(routed)),
        "answers_shown": len(shown),
        "wrong_answers_shown": sum(r["wrong_answer_shown"] for r in ok),
        "confidently_wrong": sum(r["confidently_wrong"] for r in ok),
        "confidently_wrong_rate": _rate(sum(r["confidently_wrong"] for r in ok), len(shown)),
        "avg_seconds": round(sum(times) / len(times), 2) if times else None,
        "max_seconds": max(times) if times else None,
        "by_category": categories,
    }


def run_metadata(use_llm: bool) -> dict:
    """What was tested, so results can be compared over time."""
    import os

    from policy.index import index_info
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                capture_output=True, text=True, check=True).stdout.strip()
        # "+" means the code had uncommitted changes when the eval ran.
        changed = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                                 capture_output=True, text=True, check=True).stdout.strip()
        if changed:
            commit += "+"
    except Exception:
        commit = ""
    info = index_info()
    return {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "git_commit": commit,
        "mode": "azure" if use_llm else "offline",
        "chat_deployment": os.getenv("AZURE_OPENAI_DEPLOYMENT", "") if use_llm else "",
        "embedding_model": info.get("embedding_model", ""),
        "sections_indexed": info.get("sections", 0),
    }


def save_results(results: list[dict], summary: dict, meta: dict, folder: Path = RESULTS_DIR) -> Path:
    """Write latest.json (full detail) and add one line to history.jsonl."""
    folder.mkdir(parents=True, exist_ok=True)
    latest = folder / "latest.json"
    latest.write_text(json.dumps({"meta": meta, "summary": summary, "results": results}, indent=2),
                      encoding="utf-8")
    with (folder / "history.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({**meta, **{k: v for k, v in summary.items() if k != "by_category"}}) + "\n")
    return latest


def load_latest(folder: Path = RESULTS_DIR) -> dict | None:
    path = folder / "latest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def load_history(folder: Path = RESULTS_DIR) -> list[dict]:
    path = folder / "history.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

