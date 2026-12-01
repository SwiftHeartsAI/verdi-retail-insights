"""
Assistant insights page (Store team): how the policy assistant is used, and how
well it works.

Usage (from the question log in data/assistant.db):
  - how many questions, and how many were answered without a person
  - questions per day, answered vs handed off
  - which policies people ask about, and the most cited sections
  - why questions went to a person, and which team
  - questions the policies don't answer, and gaps managers flagged
  - questions and handoff rate by store

Evaluation (from evals/results/latest.json, saved by `python run_eval.py`):
  how the assistant scores against the golden questions.

A fresh install has no questions yet, so the sidebar can add four weeks of
clearly labelled sample activity (and remove it again).
"""

from __future__ import annotations

from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

import ui
from insights.charts import BRAND_COLOR, CATEGORICAL
from policy import usage
from policy.evaluate import load_history, load_latest
from policy.sample_activity import add_sample_activity, has_sample_activity, remove_sample_activity

ANSWERED_COLOR, HANDOFF_COLOR = CATEGORICAL[0], CATEGORICAL[1]  # blue, orange
PERIODS = {"Last 7 days": 7, "Last 28 days": 28, "All time": None}
ALL_STORES = "All stores"

# --------------------------------------------------------------------------
# Sidebar: filters and sample data
# --------------------------------------------------------------------------
with st.sidebar:
    period = st.selectbox("Period", list(PERIODS), index=1, key="insights_period")
    store_choice = st.selectbox("Store", [ALL_STORES, *ui.store_names()], key="insights_store")
    st.divider()
    sample_present = has_sample_activity()
    include_sample = st.toggle("Include sample activity", value=True, key="insights_sample",
                               disabled=not sample_present,
                               help="Four weeks of generated questions, labelled as sample data.")
    if sample_present:
        if st.button("Remove sample activity", use_container_width=True):
            remove_sample_activity()
            st.rerun()
    else:
        if st.button("Add sample activity", use_container_width=True,
                     help="Adds four weeks of realistic, clearly labelled sample questions "
                          "and handoffs, so the reports have something to show."):
            add_sample_activity()
            st.rerun()

ui.header(
    "Assistant insights",
    "What store teams ask, how often the assistant answers on its own, "
    "and where the policy documents have gaps.",
)

df = usage.load_questions(days=PERIODS[period],
                          store=None if store_choice == ALL_STORES else store_choice,
                          include_sample=include_sample)


def pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


# --------------------------------------------------------------------------
# Usage
# --------------------------------------------------------------------------
st.markdown("#### Usage")
if df.empty:
    st.info("No questions in this period yet. Ask some on the Ask store policy page, or add "
            "sample activity from the sidebar.", icon=":material/monitoring:")
else:
    s = usage.summary(df)
    n_sample = int(df["sample"].sum())
    scope = f"{store_choice if store_choice != ALL_STORES else str(s['stores']) + ' stores'} · {period.lower()}"
    st.caption(scope + (f" · includes {n_sample} sample questions" if n_sample else ""))

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Questions", f"{s['questions']:,}")
    c2.metric("Answered alone", pct(s["answered_alone_rate"]),
              help="Answered without a person. Sensitive topics always go to a person.")
    c3.metric("Handed off", f"{s['handed_off']:,}", help=f"{pct(s['handoff_rate'])} of questions")
    c4.metric("Open handoffs", s["open_handoffs"], help="Waiting in the Manager inbox")

    # Questions per day, answered vs handed off (stacked bars).
    daily = usage.daily_counts(df)
    st.markdown('<div class="verdi-label">Questions per day</div>', unsafe_allow_html=True)
    color = alt.Color("outcome:N", title=None,
                      scale=alt.Scale(domain=["Answered", "Handed off"],
                                      range=[ANSWERED_COLOR, HANDOFF_COLOR]),
                      legend=alt.Legend(orient="top", direction="horizontal"))
    chart = (alt.Chart(daily).mark_bar(stroke="#ffffff", strokeWidth=1, cornerRadiusEnd=2)
             .encode(x=alt.X("date:T", title=None, axis=alt.Axis(format="%b %-d", grid=False, labelColor="#6b6b6b")),
                     y=alt.Y("questions:Q", title=None, stack="zero",
                             axis=alt.Axis(gridColor="#e1e0d9", labelColor="#6b6b6b", tickCount=4)),
                     color=color,
                     order=alt.Order("outcome:N", sort="ascending"),
                     tooltip=[alt.Tooltip("date:T", title="Day", format="%a %b %-d"),
                              alt.Tooltip("outcome:N", title="Outcome"),
                              alt.Tooltip("questions:Q", title="Questions")])
             .properties(height=220)
             .configure_view(strokeWidth=0))
    st.altair_chart(chart, use_container_width=True)

    left, right = st.columns(2)
    with left:
        st.markdown('<div class="verdi-label">What people ask about</div>', unsafe_allow_html=True)
        tp = usage.topics(df)
        bars = (alt.Chart(tp).mark_bar(color=BRAND_COLOR, cornerRadiusEnd=4, height=16)
                .encode(x=alt.X("questions:Q", title=None, axis=alt.Axis(grid=False, labels=False, ticks=False, domain=False)),
                        y=alt.Y("topic:N", title=None, sort="-x", axis=alt.Axis(labelColor="#1a1a1a", labelLimit=200)),
                        tooltip=[alt.Tooltip("topic:N", title="Policy"),
                                 alt.Tooltip("questions:Q", title="Questions")]))
        labels = bars.mark_text(align="left", dx=4, color="#6b6b6b").encode(text="questions:Q")
        st.altair_chart((bars + labels).properties(height=max(160, 26 * len(tp))).configure_view(strokeWidth=0),
                        use_container_width=True)
        st.caption("By the first policy each answer cited.")
    with right:
        st.markdown('<div class="verdi-label">Why questions went to a person</div>', unsafe_allow_html=True)
        reasons = usage.handoff_reasons(df)
        if reasons.empty:
            st.caption("No handoffs in this period.")
        else:
            # Shorter labels for the chart: "Sensitive topic: injury" -> "Injury".
            reasons["label"] = (reasons["reason"].str.replace("Sensitive topic: ", "", regex=False)
                                .str.replace("The policies don't clearly answer it", "Not covered by the policies")
                                .str.replace("No policy section matched the question", "Not covered by the policies")
                                .str.capitalize())
            reasons = reasons.groupby(["label", "team"], as_index=False)["handoffs"].sum()
            rbars = (alt.Chart(reasons).mark_bar(color=HANDOFF_COLOR, cornerRadiusEnd=4, height=16)
                     .encode(x=alt.X("handoffs:Q", title=None,
                                     axis=alt.Axis(grid=False, labels=False, ticks=False, domain=False)),
                             y=alt.Y("label:N", title=None, sort="-x",
                                     axis=alt.Axis(labelColor="#1a1a1a", labelLimit=200)),
                             tooltip=[alt.Tooltip("label:N", title="Reason"),
                                      alt.Tooltip("team:N", title="Sent to"),
                                      alt.Tooltip("handoffs:Q", title="Handoffs")]))
            rlabels = rbars.mark_text(align="left", dx=4, color="#6b6b6b").encode(text="handoffs:Q")
            st.altair_chart((rbars + rlabels).properties(height=max(160, 26 * len(reasons)))
                            .configure_view(strokeWidth=0), use_container_width=True)
            st.caption("Hover a bar to see which team it went to.")

    st.markdown('<div class="verdi-label">Questions the assistant couldn\'t answer</div>',
                unsafe_allow_html=True)
    un = usage.unanswered(df)
    if un.empty:
        st.caption("Every question in this period got an answer.")
    else:
        st.dataframe(un, hide_index=True, use_container_width=True, column_config={
            "question": st.column_config.TextColumn("Question", width="large"),
            "times_asked": st.column_config.NumberColumn("Times asked"),
            "stores": st.column_config.NumberColumn("Stores"),
            "last_asked": st.column_config.DatetimeColumn("Last asked", format="MMM D, h:mm a"),
            "flagged_gap": st.column_config.CheckboxColumn("Policy gap flagged"),
        })
        gaps = usage.flagged_gaps(df)
        if not gaps.empty:
            top = gaps.iloc[0]
            st.caption(f"Managers flagged {len(gaps)} question{'s' if len(gaps) != 1 else ''} as policy gaps. "
                       f"Most often: \u201c{top['question']}\u201d ({top['times_flagged']} times). "
                       "Adding these to the policy documents would let the assistant answer them.")

    left, right = st.columns(2)
    with left:
        st.markdown('<div class="verdi-label">By store</div>', unsafe_allow_html=True)
        st.dataframe(usage.by_store(df), hide_index=True, use_container_width=True, column_config={
            "store": "Store", "questions": st.column_config.NumberColumn("Questions"),
            "handoff_rate": st.column_config.ProgressColumn("Handed off", format="%.0f%%",
                                                            min_value=0, max_value=100),
            "open_handoffs": st.column_config.NumberColumn("Open"),
        })
    with right:
        st.markdown('<div class="verdi-label">Most cited policy sections</div>', unsafe_allow_html=True)
        st.dataframe(usage.most_cited(df), hide_index=True, use_container_width=True, column_config={
            "section": "Section", "times_cited": st.column_config.NumberColumn("Times cited")})

st.divider()

# --------------------------------------------------------------------------
# Evaluation
# --------------------------------------------------------------------------
latest = load_latest()

st.markdown("#### Evaluation")
if latest is None:
    st.info("No evaluation results yet. Run `python run_eval.py` to test the assistant "
            "against the golden questions.", icon=":material/fact_check:")
    st.stop()

meta, summary, results = latest["meta"], latest["summary"], latest["results"]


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
