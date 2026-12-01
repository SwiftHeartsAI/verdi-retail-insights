"""
Ask store policy page (Store team): the Store Associate Assistant.

Associates ask policy and procedure questions in plain English. Answers come
only from Verdi's policy documents, with the sections they came from, and
questions the documents don't clearly cover are handed to a person.

Placeholder for now: the chat arrives once the policy documents and search
are built.
"""

import streamlit as st

import ui

ui.header(
    "Ask store policy",
    "Answers come only from Verdi's policy documents, with sources. "
    "If it isn't sure, it asks a manager.",
)

st.info("Coming soon: chat with cited answers from the Verdi policy documents, "
        "and handoff to a manager or HR when the documents don't cover a question.",
        icon=":material/construction:")
