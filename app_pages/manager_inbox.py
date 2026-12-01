"""
Manager inbox page (Store team): questions the policy assistant handed off.

Managers see open handoffs for their store, the sources the assistant found
and why it wasn't sure, and reply. The reply is shown back to the associate.

Placeholder for now: arrives with the handoff step.
"""

import streamlit as st

import ui

ui.header(
    "Manager inbox",
    "Questions the policy assistant wasn't sure about, waiting for a person to answer.",
)

st.info("Coming soon: open handoffs by store, with the question, the sources found, "
        "the reason for the handoff and a reply box.",
        icon=":material/construction:")
