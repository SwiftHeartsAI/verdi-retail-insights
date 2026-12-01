"""
Ask store policy page (Store team): the Store Associate Assistant.

Associates ask policy and procedure questions in plain English, as a chat.
Answers come only from Verdi's policy documents and cite the sections they
came from; each citation opens the policy text it points to.

Flow for each question (see policy/answer.py):
  1. Search finds the best policy sections for the person's role
  2. Azure OpenAI answers from those sections only, citing each one
  3. Code checks every citation is real before showing the answer
  4. If the policies don't clearly answer it, the page says so

How the chat survives reruns: every question and answer is kept in
st.session_state.policy_chat, and the whole conversation is redrawn from it
each time the page runs.
"""

from __future__ import annotations

import html
import sqlite3
import time

import streamlit as st

import ui
from insights import DB_PATH
from insights import llm
from policy.answer import ANSWERED, NOT_FOUND, OFFLINE, Answer, answer_question
from policy.index import ensure_index

# Rebuilds the index only if a policy document (or the embedding setting) changed.
index = ensure_index()
meaning_search = bool(index.get("embedding_model"))
azure_ready = llm.is_configured()

EXAMPLES = [
    "How long does a customer have to get a price adjustment?",
    "Can a customer return a final sale item?",
    "A customer slipped near register 2, what do I do?",
    "I got a text from corporate asking me to buy gift cards. Is it real?",
]


@st.cache_data
def store_names() -> list[str]:
    """Store names from the sales database, e.g. 'Verdi Tampa Westshore'."""
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as con:
        return [r[0] for r in con.execute("SELECT store_name FROM stores ORDER BY store_id")]


# Each turn is {"question": str, "answer": Answer, "elapsed": seconds}.
if "policy_chat" not in st.session_state:
    st.session_state.policy_chat = []

# --------------------------------------------------------------------------
# Sidebar: who is asking (for the demo there is no sign-in), and settings
# --------------------------------------------------------------------------
with st.sidebar:
    role_label = st.radio("Demo role", ["Associate", "Manager"], horizontal=True, key="policy_role",
                          help="Associates can't see manager-only documents.")
    st.selectbox("Store", store_names(), key="policy_store")
    st.divider()
    offline = st.toggle(
        "Offline mode", value=not azure_ready, key="policy_offline",
        help="Shows the best matching policy section word for word, with no Azure call.",
    )
    if not azure_ready:
        st.warning("Azure OpenAI not configured: offline mode is on.", icon="⚠️")
    if st.button("Clear chat", use_container_width=True):
        st.session_state.policy_chat = []
        st.rerun()
    st.divider()
    st.markdown(f"**{index.get('sections', 0)} policy sections** indexed")
    if meaning_search:
        st.caption(f"Search: keywords + meaning ({index['embedding_model']})")
    else:
        st.caption("Search: keywords only. Add AZURE_OPENAI_EMBEDDING_DEPLOYMENT "
                   "to `.env` to also search by meaning.")
    st.caption("Synthetic policy documents for demonstration only.")

role = role_label.lower()


# --------------------------------------------------------------------------
# Drawing one answer
# --------------------------------------------------------------------------
def card(text: str, css_class: str = "answer-card") -> None:
    """Text in a styled card. The model's text is escaped so it can't inject HTML."""
    body = html.escape(text).replace("\n", "<br>")
    st.markdown(f'<div class="{css_class}">{body}</div>', unsafe_allow_html=True)


def show_sources(answer: Answer) -> None:
    """One fold-out per cited section, numbered to match the [1], [2] markers."""
    for i, h in enumerate(answer.sources, start=1):
        with st.expander(f"[{i}] {h.citation} · {h.heading}"):
            st.caption(f"{h.doc_title} · {h.parent_heading} · version {h.version}, "
                       f"effective {h.effective_date}")
            st.markdown(h.text)
            if h.replaces:
                st.caption(f"Replaces the older rule in {h.replaces.citation} "
                           f"(effective {h.replaces.effective_date}), which is no longer in effect.")


def show_answer(answer: Answer, elapsed: float) -> None:
    if answer.status == ANSWERED:
        card(answer.text)
        show_sources(answer)
    elif answer.status == OFFLINE:
        card(answer.text)
        show_sources(answer)
        st.caption("Offline mode: this is the policy text itself, not a written answer.")
    else:  # NOT_FOUND
        card("I couldn't find a clear answer to this in Verdi's policies, so I won't guess. "
             "Please check with the manager on duty.", "handoff-card")
        if answer.searched:
            with st.expander("Policy sections I checked"):
                for h in answer.searched:
                    st.markdown(f"- {h.citation} · {h.heading}")
    st.caption(f"{answer.source} · {elapsed:.1f}s")


# --------------------------------------------------------------------------
# Main page
# --------------------------------------------------------------------------
ui.header(
    "Ask store policy",
    "Answers come only from Verdi's policy documents, with sources. "
    "If it isn't sure, it says so.",
)

# Example questions while the chat is empty, to get people started.
picked = None
if not st.session_state.policy_chat:
    st.markdown('<div class="verdi-label">Try an example</div>', unsafe_allow_html=True)
    for col, example in zip(st.columns(len(EXAMPLES)), EXAMPLES):
        if col.button(example, use_container_width=True, key=f"policy_ex_{example}"):
            picked = example

# Redraw the conversation so far.
for turn in st.session_state.policy_chat:
    with st.chat_message("user"):
        st.markdown(turn["question"])
    with st.chat_message("assistant"):
        show_answer(turn["answer"], turn["elapsed"])

# chat_input stays pinned at the bottom of the page. It returns the text once,
# on the rerun right after the person presses Enter.
typed = st.chat_input("Ask about returns, cash handling, safety, scheduling...")
question = (typed or picked or "").strip()

if question:
    history = [t["question"] for t in st.session_state.policy_chat]
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Checking the policies..."):
            start = time.perf_counter()
            answer = answer_question(question, role=role, history=history, use_llm=not offline)
            elapsed = time.perf_counter() - start
        show_answer(answer, elapsed)
    st.session_state.policy_chat.append({"question": question, "answer": answer, "elapsed": elapsed})
    if not history:
        st.rerun()  # first question: redraw without the example buttons
