"""
Assistant insights page (Store team): how well the policy assistant works.

For now this shows the latest evaluation against the golden questions
(evals/golden_questions.json), saved by `python run_eval.py`. It reads the
saved results file, so the page works anywhere, even without Azure.

Usage reporting from the question log (top topics, handoff rate, policy gaps)
is added in the next step.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

import ui
from policy.evaluate import load_history, load_latest

ui.header(
    "Assistant insights",
    "How well the policy assistant answers, and where it hands off to a person.",
)

latest = load_latest()

st.markdown("#### Evaluation")
if latest is None:
    st.info("No evaluation results yet. Run `python run_eval.py` to test the assistant "
            "against the golden questions.", icon=":material/fact_check:")
    st.stop()

meta, summary, results = latest["meta"], latest["summary"], latest["results"]


def pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


run_at = datetime.fromisoformat(meta["run_at"]).strftime("%b %-d, %Y %-I:%M %p")
st.caption(f"{summary['total']} golden questions · run {run_at} · commit {meta['git_commit'] or 'unknown'} · "
           f"{meta['chat_deployment'] or meta['mode']} · "
           f"{'keywords + ' + meta['embedding_model'] if meta['embedding_model'] else 'keyword search'}")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Passed", f"{summary['passed']}/{summary['total']}", help="Right outcome, team, sources and facts")
c2.metric("Confidently wrong", summary["confidently_wrong"],
          help="Wrong answers shown with high confidence. The number that matters most: target 0.")
c3.metric("Citation accuracy", pct(summary["citation_accuracy"]),
          help="Shown answers citing an expected policy section")
c4.metric("Handoff recall", pct(summary["handoff_recall"]),
          help="Questions that needed a person and got one")
st.caption(f"Handoff precision {pct(summary['handoff_precision'])} (handoffs that were needed) · "
           f"route accuracy {pct(summary['route_accuracy'])} · "
           f"wrong answers shown at any confidence: {summary['wrong_answers_shown']} · "
           f"average {summary['avg_seconds']}s per question")

# Results by category.
by_cat = pd.DataFrame([
    {"Category": cat.replace("_", " ").capitalize(), "Passed": f"{c['passed']}/{c['total']}",
     "Pass rate": c["passed"] / c["total"] * 100}
    for cat, c in summary["by_category"].items()
])

left, right = st.columns([2, 3])
with left:
    st.markdown('<div class="verdi-label">By category</div>', unsafe_allow_html=True)
    st.dataframe(by_cat, hide_index=True, use_container_width=True, column_config={
        "Pass rate": st.column_config.ProgressColumn("Pass rate", format="%.0f%%", min_value=0, max_value=100),
    })
with right:
    history = load_history()
    st.markdown('<div class="verdi-label">Run history</div>', unsafe_allow_html=True)
    if history:
        hist = pd.DataFrame([{
            "Run": datetime.fromisoformat(h["run_at"]).strftime("%b %-d %-I:%M %p"),
            "Commit": h.get("git_commit", ""),
            "Passed": f"{h['passed']}/{h['total']}",
            "Confidently wrong": h["confidently_wrong"],
            "Citations": pct(h.get("citation_accuracy")),
            "Handoff recall": pct(h.get("handoff_recall")),
        } for h in reversed(history)])
        st.dataframe(hist, hide_index=True, use_container_width=True)


def outcome(r: dict) -> str:
    if "error" in r:
        return "error"
    if r["shown"] and r["handed_off"]:
        return f"answered + {r['route']}"
    if r["handed_off"]:
        return f"handed to {r['route']}"
    return "answered"


st.markdown('<div class="verdi-label">Every question</div>', unsafe_allow_html=True)
table = pd.DataFrame([{
    "": "✅" if r["passed"] else ("❗" if r.get("confidently_wrong") else "❌"),
    "Id": r["id"],
    "Question": r["question"],
    "Expected": r["expected"].replace("_", " "),
    "Result": outcome(r),
    "Confidence": r.get("confidence", ""),
} for r in results])
st.dataframe(table, hide_index=True, use_container_width=True,
             column_config={"": st.column_config.TextColumn(width="small"),
                            "Question": st.column_config.TextColumn(width="large")})
st.caption("✅ passed · ❌ failed · ❗ confidently wrong (wrong answer shown with high confidence)")

failed = [r for r in results if not r["passed"]]
if failed:
    st.markdown('<div class="verdi-label">Failures in detail</div>', unsafe_allow_html=True)
    for r in failed:
        with st.expander(f"{r['id']} · {r['question']}"):
            checks = {"Outcome": r.get("outcome_ok"), "Team": r.get("route_ok"),
                      "Sources": r.get("sources_ok"), "Facts": r.get("content_ok")}
            st.markdown(" · ".join(f"{k}: {'✅' if v else '❌'}" for k, v in checks.items() if v is not None))
            st.markdown(f"**Expected:** {r['expected'].replace('_', ' ')}"
                        + (f" to {r['expected_route']}" if r.get("expected_route") else "")
                        + f" · **Got:** {outcome(r)} ({r.get('confidence', '')} confidence)")
            if r.get("answer"):
                st.markdown(f"**Answer shown:** {r['answer']}")
            if r.get("cited"):
                st.caption("Cited: " + ", ".join(r["cited"]))
            j = r.get("judge") or {}
            for label, key in (("Missing facts", "missing"), ("Wrong facts", "wrong"),
                               ("Missing text", "missing_text")):
                if j.get(key):
                    st.markdown(f"**{label}:** " + "; ".join(map(str, j[key])))
            if r.get("check_problems"):
                st.markdown("**Accuracy check found:** " + "; ".join(r["check_problems"]))
            if r.get("error"):
                st.code(r["error"])

st.caption("Run `python run_eval.py` to refresh. The golden questions live in "
           "`evals/golden_questions.json`.")
