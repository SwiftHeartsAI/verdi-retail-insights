"""
Manager inbox page (Store team): questions the policy assistant handed off.

Each ticket shows the question, why it was handed off, what the associate was
already shown, and the policy sections the assistant checked. The manager
replies here, and the reply appears under the question in the associate's
chat. Ticking "policy gap" flags questions the documents should cover, which
the Assistant insights page reports on.
"""

from __future__ import annotations

from datetime import datetime

import streamlit as st

import ui
from policy import store as records
from policy.triage import HR, LP, STORE_MANAGER

ALL_STORES = "All stores"
TEAMS = ["All teams", STORE_MANAGER, HR, LP]
STATUSES = {"Open": records.OPEN, "Answered": records.ANSWERED, "All": None}

# --------------------------------------------------------------------------
# Sidebar filters
# --------------------------------------------------------------------------
with st.sidebar:
    stores = [ALL_STORES, *ui.store_names()]
    # Start on the store chosen on the Ask store policy page, if there is one.
    current = st.session_state.get("store")
    store_filter = st.selectbox("Store", stores, key="inbox_store",
                                index=stores.index(current) if current in stores else 0)
    team_filter = st.radio("Team", TEAMS, key="inbox_team")
    status_label = st.radio("Status", list(STATUSES), horizontal=True, key="inbox_status")
    st.divider()
    st.caption("Demo: every team's tickets are visible here. In production, Human "
               "Resources and Loss Prevention tickets would be visible only to those teams.")

# --------------------------------------------------------------------------
# Main page
# --------------------------------------------------------------------------
ui.header(
    "Manager inbox",
    "Questions the policy assistant wasn't sure about, or that a person must see. "
    "Your reply appears in the associate's chat.",
)

handoffs = records.list_handoffs(
    store=None if store_filter == ALL_STORES else store_filter,
    route_to=None if team_filter == "All teams" else team_filter,
    status=STATUSES[status_label],
)

# Summary numbers for the current store and team (ignoring the status filter).
everything = records.list_handoffs(
    store=None if store_filter == ALL_STORES else store_filter,
    route_to=None if team_filter == "All teams" else team_filter,
)
c1, c2, c3 = st.columns(3)
c1.metric("Open", sum(h.status == records.OPEN for h in everything))
c2.metric("Answered", sum(h.status == records.ANSWERED for h in everything))
c3.metric("Policy gaps flagged", sum(h.doc_gap for h in everything))

if not handoffs:
    st.info("Nothing here. Questions the assistant hands off will appear in this inbox.",
            icon=":material/inbox:")


def when(timestamp: str) -> str:
    """'2026-12-01T14:05:09' -> 'Dec 1, 2:05 PM'."""
    t = datetime.fromisoformat(timestamp)
    return t.strftime("%b %-d, %-I:%M %p")


for h in handoffs:
    with st.container(border=True):
        badge = "Open" if h.status == records.OPEN else "Answered"
        sample_tag = " · :gray-badge[Sample data]" if h.sample else ""
        st.markdown(f"**{h.ticket} · {h.route_to}** · {badge}{sample_tag}")
        st.markdown(f"> {h.question}")
        st.caption(f"{h.store or 'Unknown store'} · {(h.role or '').capitalize()} · {when(h.created_at)}")
        st.markdown(f"**Why it's here:** {h.reason_text}"
                    + (f". Accuracy check: {h.detail}" if h.detail else ""))

        if h.bot_answer:
            with st.expander("What the associate was shown"):
                st.markdown(h.bot_answer)
        if h.sections:
            with st.expander(f"Policy sections the assistant checked ({len(h.sections)})"):
                st.markdown("\n".join(f"- {s}" for s in h.sections))

        if h.status == records.OPEN:
            with st.form(f"reply_{h.id}", border=False):
                reply = st.text_area("Your reply", key=f"reply_text_{h.id}",
                                     placeholder="Write the answer the associate will see...")
                gap = st.checkbox("Policy gap: the documents should cover this", key=f"gap_{h.id}")
                if st.form_submit_button("Send reply", type="primary"):
                    if not reply.strip():
                        st.warning("Write a reply first.")
                    else:
                        records.reply_to_handoff(h.id, reply, replied_by=h.route_to, doc_gap=gap)
                        st.toast(f"Reply sent for {h.ticket}", icon=":material/check:")
                        st.rerun()
        else:
            st.success(f"**{h.replied_by}** replied {when(h.replied_at)}: {h.reply}")
            if h.doc_gap:
                st.caption("Flagged as a policy gap.")
