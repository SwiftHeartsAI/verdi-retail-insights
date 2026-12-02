"""
Ask store policy page (Store team): the Store Associate Assistant.

Associates ask policy and procedure questions in plain English, as a chat.
Answers come only from Verdi's policy documents and cite the sections they
came from; each citation opens the policy text it points to.

Flow for each question (see policy/assistant.py):
  1. Search finds the best policy sections for the person's role
  2. Azure OpenAI answers from those sections only, citing each one
  3. A second pass checks every statement against its cited section
  4. The assistant answers, answers with "confirm with your manager", or
     hands the question to a person (Manager inbox). Sensitive topics such
     as harassment, pay and injuries always reach a person.
  5. When the manager replies, the reply appears under the question here

How the chat survives reruns: every question and response is kept in
st.session_state.policy_chat, and the whole conversation is redrawn from it
each time the page runs.
"""

from __future__ import annotations

import html
import uuid

import streamlit as st

import ui
from insights import llm
from policy import store as records
from policy.answer import OFFLINE
from policy.assistant import HIGH, LOW, MEDIUM, Response, ask_a_person, respond
from policy.index import ensure_index
from policy.triage import STORE_MANAGER

# Rebuilds the index only if a policy document or the embedding model changed.
index = ensure_index()
meaning_search = bool(index.get("embedding_model"))
azure_ready = llm.is_configured()

EXAMPLES = [
    "How long does a customer have to get a price adjustment?",
    "A customer slipped near register 2, what do I do?",
    "Can I get paid for the hour I stayed late?",
    "My drawer is $3 short at count-out. Do I need to report it?",
]

# Each turn is {"question": str, "response": Response}.
if "policy_chat" not in st.session_state:
    st.session_state.policy_chat = []
# A random id for this browser session, so handoff replies find their way back.
if "session_id" not in st.session_state:
    st.session_state.session_id = uuid.uuid4().hex

# --------------------------------------------------------------------------
# Sidebar: who is asking (for the demo there is no sign-in), and settings
# --------------------------------------------------------------------------
with st.sidebar:
    role_label = st.radio("Demo role", ["Associate", "Manager"], horizontal=True, key="demo_role",
                          help="Associates can't see manager-only documents.")
    store = st.selectbox("Store", ui.store_names(), key="store")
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
    elif index.get("embedding_error"):
        st.warning("Meaning search is unavailable because the embedding deployment didn't "
                   "respond, so search is using keywords only. Check "
                   "AZURE_OPENAI_EMBEDDING_DEPLOYMENT in `.env`; the app tries again "
                   "on the next page load.", icon="⚠️")
    else:
        st.caption("Search: keywords only (offline mode: meaning search needs Azure).")
    st.caption("Synthetic policy documents for demonstration only.")

role = role_label.lower()


# --------------------------------------------------------------------------
# Drawing one response
# --------------------------------------------------------------------------
def card(text: str, css_class: str = "answer-card") -> None:
    """Text in a styled card. The model's text is escaped so it can't inject HTML."""
    body = html.escape(text).replace("\n", "<br>")
    st.markdown(f'<div class="{css_class}">{body}</div>', unsafe_allow_html=True)


def show_sources(response: Response) -> None:
    """One fold-out per cited section, numbered to match the [1], [2] markers."""
    for i, h in enumerate(response.answer.sources, start=1):
        with st.expander(f"[{i}] {h.citation} · {h.heading}"):
            st.caption(f"{h.doc_title} · {h.parent_heading} · version {h.version}, "
                       f"effective {h.effective_date}")
            st.markdown(h.text)
            if h.replaces:
                st.caption(f"Replaces the older rule in {h.replaces.citation} "
                           f"(effective {h.replaces.effective_date}), which is no longer in effect.")


def team_name(route_to: str) -> str:
    """'Store manager' -> 'the store manager'; team names stay as they are."""
    return "the store manager" if route_to == STORE_MANAGER else route_to


def show_handoff(response: Response) -> None:
    """Where the question went, and the reply once there is one."""
    # Re-read the ticket each time, so a reply sent from the inbox shows up.
    h = records.get_handoff(response.handoff.id)
    to = team_name(h.route_to)
    if h.status == records.OPEN:
        if response.show_answer:
            text = (f"Because this is about {response.topic.label}, I've also sent it to "
                    f"{to} so a person follows up." if response.topic else
                    f"I've sent this to {to}.")
            st.info(f"{text} Ticket {h.ticket}.", icon=":material/person_raised_hand:")
        else:
            who = (f"Because this is about {response.topic.label}, " if response.topic else
                   "I'm not sure about this one, so ")
            card(f"{who}I've sent your question to {to} instead of guessing. "
                 f"You'll see their reply here. Ticket {h.ticket}.", "handoff-card")
    else:
        st.success(f"**Reply from {h.replied_by}** (ticket {h.ticket}): {h.reply}",
                   icon=":material/mark_chat_read:")


def show_response(response: Response, turn_index: int) -> None:
    a = response.answer
    if response.urgent:
        st.error(response.topic.guidance, icon=":material/emergency:")

    if response.show_answer:
        card(a.text)
        show_sources(response)
        if response.confidence == MEDIUM:
            st.caption("Please confirm with your manager: "
                       + ("offline mode shows the policy text itself, not a written answer."
                          if a.status == OFFLINE else
                          "the policies may only partly cover this."))

    if response.topic and response.topic.guidance and not response.urgent:
        st.caption(response.topic.guidance)

    if response.handoff:
        show_handoff(response)
    elif response.show_answer:
        # Let the associate ask a person anyway.
        if st.button("Still not sure? Ask a manager", key=f"ask_{turn_index}", type="tertiary",
                     icon=":material/person_raised_hand:"):
            ask_a_person(response, store=store, role=role, session_id=st.session_state.session_id)
            st.rerun()

    if response.confidence == LOW and a.searched:
        with st.expander("Policy sections I checked"):
            for h in a.searched:
                st.markdown(f"- {h.citation} · {h.heading}")

    label = {HIGH: "High confidence", MEDIUM: "Medium confidence", LOW: "Not sure"}[response.confidence]
    checked = (" · checked" if response.check and response.check.supported else "")
    st.caption(f"{label}{checked} · {a.source} · {response.elapsed:.1f}s")


# --------------------------------------------------------------------------
# Main page
# --------------------------------------------------------------------------
ui.header(
    "Ask store policy",
    "Answers come only from Verdi's policy documents, with sources. "
    "If it isn't sure, it asks a person.",
)

# A fold-out overview for anyone who wants to know more, like the one on
# Sales insights. The text lives in about_policy.md in the repo root, so it
# can be edited without code changes.
ABOUT_PATH = ui.ROOT / "about_policy.md"
if ABOUT_PATH.exists():
    with st.expander("Business overview"):
        st.markdown(ABOUT_PATH.read_text(encoding="utf-8"))

# Example questions while the chat is empty, to get people started.
picked = None
if not st.session_state.policy_chat:
    st.markdown('<div class="verdi-label">Try an example</div>', unsafe_allow_html=True)
    for col, example in zip(st.columns(len(EXAMPLES)), EXAMPLES):
        if col.button(example, use_container_width=True, key=f"policy_ex_{example}"):
            picked = example

# Redraw the conversation so far.
for i, turn in enumerate(st.session_state.policy_chat):
    with st.chat_message("user"):
        st.markdown(turn["question"])
    with st.chat_message("assistant"):
        show_response(turn["response"], i)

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
            response = respond(question, role=role, store=store, history=history,
                               session_id=st.session_state.session_id, use_llm=not offline)
    st.session_state.policy_chat.append({"question": question, "response": response})
    # Redraw from the saved chat: hides the examples and updates the inbox count.
    st.rerun()
