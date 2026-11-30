"""
Retail Insights Assistant - Verdi Home and Style

Store managers and merchandisers ask sales questions in plain English and get
a short answer, a table and a chart in seconds.

Flow for each question:
  1. Azure OpenAI writes a SQLite query from the question + database schema
  2. The safety layer checks it is a single read-only SELECT
  3. The query runs on a read-only connection with row and time limits
  4. Azure OpenAI summarises the result in 1-2 plain sentences
  5. The app shows the answer, an automatic chart, the table and the SQL

Run:  streamlit run app.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from insights import DB_PATH
from insights import llm
from insights.charts import auto_chart
from insights.demo_answers import EXAMPLE_QUESTIONS
from insights.pipeline import answer_question
from insights.schema import get_schema_context
from insights.sql_guard import MAX_ROWS

st.set_page_config(page_title="Retail Insights Assistant | Verdi Home and Style",
                   page_icon="🌿", layout="wide")

# --------------------------------------------------------------------------
# Light styling: brand header and answer card
# --------------------------------------------------------------------------
st.markdown(
    """
    <style>
      .block-container {padding-top: 3.5rem; max-width: 1200px;}
      .verdi-header {display:flex; align-items:baseline; gap:.75rem; margin-bottom:.25rem;}
      .verdi-brand {font-size:.85rem; letter-spacing:.12em; text-transform:uppercase;
                    color:#1b7f5f; font-weight:700;}
      h1.verdi-title {font-size:2.2rem; font-weight:700; margin:0; padding:0;}
      .verdi-sub {color:#5b6b64; margin-bottom:1.25rem;}
      .answer-card {background:#eef6f2; border-left:5px solid #1b7f5f; border-radius:8px;
                    padding:1rem 1.25rem; font-size:1.1rem; line-height:1.5; margin:.5rem 0 1rem;}
      div[data-testid="stButton"] button {min-height:3.6rem; height:100%;}
      div[data-testid="stButton"] button p {white-space:normal; line-height:1.3; text-align:center;}
    </style>
    """,
    unsafe_allow_html=True,
)

# --------------------------------------------------------------------------
# Make sure the data exists. The database is not stored in git, so on a fresh
# deployment (e.g. Streamlit Community Cloud) it is built on first start.
# --------------------------------------------------------------------------
if not DB_PATH.exists():
    with st.spinner("First start: building the sample database (about 10 seconds)..."):
        subprocess.run([sys.executable, str(Path(__file__).parent / "generate_data.py")], check=True)

# --------------------------------------------------------------------------
# Azure settings: from .env locally, or from Streamlit secrets when deployed
# --------------------------------------------------------------------------
try:
    for _name in [*llm.REQUIRED_SETTINGS, "AZURE_OPENAI_API_VERSION"]:
        if _name in st.secrets and not os.getenv(_name):
            os.environ[_name] = str(st.secrets[_name])
except Exception:
    pass  # no secrets file locally, which is fine: .env is used instead

schema = get_schema_context(DB_PATH)
azure_ready = llm.is_configured()

# --------------------------------------------------------------------------
# Sidebar
# --------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### 🌿 Verdi Home and Style")
    st.caption("Off-price apparel and home · 10 Florida stores")
    st.markdown(
        "Ask a question about sales in plain English. The assistant writes the "
        "database query, checks it is read-only, runs it and explains the result."
    )
    st.divider()
    st.markdown(f"**Data covers** {schema['min_date']} to {schema['max_date']}")
    st.caption("Synthetic sample data for demonstration only.")
    st.divider()
    demo_mode = st.toggle(
        "Demo mode (offline)",
        value=not azure_ready,
        help="Uses pre-written, tested queries for the five example questions. "
             "No internet or Azure connection needed.",
    )
    if azure_ready:
        st.success("Azure OpenAI connected", icon="✅")
    else:
        st.warning("Azure OpenAI not configured: add your settings to `.env`. "
                   "Demo mode is on.", icon="⚠️")
    st.divider()
    st.markdown("**Safety**")
    st.caption(f"Read-only SELECT queries only · max {MAX_ROWS} rows · "
               "5-second time limit · SQL shown for review")


def column_formats(df: pd.DataFrame) -> dict:
    """Readable table formatting: dollars for money, % for rates."""
    cfg = {}
    for col in df.columns:
        label = col.replace("_", " ").capitalize()
        lc = col.lower()
        if not pd.api.types.is_numeric_dtype(df[col]):
            cfg[col] = st.column_config.TextColumn(label)
        elif any(k in lc for k in ("revenue", "sales", "discount_amount", "price", "amount")):
            cfg[col] = st.column_config.NumberColumn(label, format="dollar")
        elif "pct" in lc or "rate" in lc:
            cfg[col] = st.column_config.NumberColumn(label, format="%.1f%%")
        else:
            cfg[col] = st.column_config.NumberColumn(label, format="localized")
    return cfg


# --------------------------------------------------------------------------
# Main page
# --------------------------------------------------------------------------
st.markdown(
    '<div class="verdi-brand">Verdi Home and Style</div>'
    '<div class="verdi-header"><h1 class="verdi-title">Retail Insights Assistant</h1></div>'
    '<div class="verdi-sub">Ask about sales in plain English. Get an answer, a table and a chart '
    'in seconds, with no waiting for a report.</div>',
    unsafe_allow_html=True,
)

if "question" not in st.session_state:
    st.session_state.question = ""

st.markdown("**Try an example**")
cols = st.columns(len(EXAMPLE_QUESTIONS))
for col, example in zip(cols, EXAMPLE_QUESTIONS):
    if col.button(example, use_container_width=True):
        st.session_state.question = example
        st.session_state.run = True

with st.form("ask", clear_on_submit=False, border=False):
    q_col, b_col = st.columns([6, 1])
    question = q_col.text_input(
        "Your question", key="question", label_visibility="collapsed",
        placeholder="e.g. Which region had the highest revenue in October?",
    )
    submitted = b_col.form_submit_button("Ask", type="primary", use_container_width=True)

if submitted or st.session_state.pop("run", False):
    if not question.strip():
        st.info("Type a question or pick an example above.")
    else:
        with st.spinner("Thinking: writing the query, checking it and running it..."):
            start = time.perf_counter()
            res = answer_question(question.strip(), schema, DB_PATH, use_demo=demo_mode)
            res["elapsed"] = time.perf_counter() - start
            st.session_state.result = res
        if res["fell_back"]:
            st.toast("Azure OpenAI unavailable, so this is the pre-written demo answer.", icon="⚠️")

result = st.session_state.get("result")
if result:
    st.markdown(f"#### {result['question']}")
    if result["error"]:
        (st.warning if result["refused"] else st.error)(result["error"], icon="🛡️" if result["refused"] else "⚠️")
    else:
        st.markdown(f'<div class="answer-card">{result["summary"]}</div>', unsafe_allow_html=True)
        df = result["df"]

        chart = auto_chart(df)
        if chart is not None:
            st.altair_chart(chart, use_container_width=True)

        st.dataframe(df, hide_index=True, use_container_width=True, column_config=column_formats(df))
        caption = f"{len(df)} row{'' if len(df) == 1 else 's'} · {result['source']} · {result['elapsed']:.1f}s"
        if result["truncated"]:
            caption += f" · showing the first {MAX_ROWS} rows only"
        st.caption(caption)

    if result["sql"]:
        with st.expander("See the SQL behind this answer"):
            st.code(result["sql"], language="sql")
            if result["note"]:
                st.caption(f"Assumption: {result['note']}")
            st.caption("Checked by the safety layer: read-only SELECT, single statement, row and time limits.")
