"""
Assistant insights page (Store team): how the policy assistant is being used.

Shows what associates ask about, how often the assistant answers versus hands
off, the least confident questions, the most cited documents and the latest
evaluation results.

Placeholder for now: arrives once there are questions to report on.
"""

import streamlit as st

import ui

ui.header(
    "Assistant insights",
    "What store teams ask, how often the assistant answers, and where the policy documents have gaps.",
)

st.info("Coming soon: questions this week, answered vs handed off, top topics, "
        "least confident questions, most cited documents and evaluation results.",
        icon=":material/construction:")
