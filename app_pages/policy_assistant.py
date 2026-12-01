"""
Ask store policy page (Store team): the Store Associate Assistant.

Associates ask policy and procedure questions in plain English. Answers come
only from Verdi's policy documents, with the sections they came from, and
questions the documents don't clearly cover are handed to a person.

For now this page is a search preview: it shows the policy sections the
assistant would read before answering. The chat with written, cited answers
is the next step and will use exactly these results.
"""

import sqlite3

import streamlit as st

import ui
from insights import DB_PATH
from policy.index import ensure_index
from policy.retrieve import search

# Rebuilds the index only if a policy document (or the embedding setting) changed.
index = ensure_index()
meaning_search = bool(index.get("embedding_model"))


@st.cache_data
def store_names() -> list[str]:
    """Store names from the sales database, e.g. 'Verdi Tampa Westshore'."""
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as con:
        return [r[0] for r in con.execute("SELECT store_name FROM stores ORDER BY store_id")]


# --------------------------------------------------------------------------
# Sidebar: who is asking (for the demo there is no sign-in)
# --------------------------------------------------------------------------
with st.sidebar:
    role_label = st.radio("Demo role", ["Associate", "Manager"], horizontal=True, key="policy_role",
                          help="Associates can't see manager-only documents.")
    st.selectbox("Store", store_names(), key="policy_store")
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
# Main page
# --------------------------------------------------------------------------
ui.header(
    "Ask store policy",
    "Answers come only from Verdi's policy documents, with sources. "
    "If it isn't sure, it asks a manager.",
)

st.info("Search preview: these are the policy sections the assistant reads before it "
        "answers. Written answers with citations and manager handoff come next.",
        icon=":material/search:")

EXAMPLES = [
    "How long does a customer have to get a price adjustment?",
    "Can a customer return a final sale item?",
    "A customer slipped near register 2, what do I do?",
    "My drawer is $12 short at count-out",
]

if "policy_question" not in st.session_state:
    st.session_state.policy_question = ""

st.markdown('<div class="verdi-label">Try an example</div>', unsafe_allow_html=True)
for col, example in zip(st.columns(len(EXAMPLES)), EXAMPLES):
    if col.button(example, use_container_width=True, key=f"policy_ex_{example}"):
        st.session_state.policy_question = example

with st.form("policy_search", border=False):
    q_col, b_col = st.columns([6, 1])
    question = q_col.text_input(
        "Your question", key="policy_question", label_visibility="collapsed",
        placeholder="e.g. Can I wear sandals on a receiving day?",
    )
    b_col.form_submit_button("Find", type="primary", use_container_width=True)

if question.strip():
    hits = search(question.strip(), role=role)
    st.markdown(f"#### {question.strip()}")
    if not hits:
        st.warning("No policy section matches this question. The assistant will hand "
                   "questions like this to a manager.", icon=":material/person_raised_hand:")
    for h in hits:
        with st.container(border=True):
            st.markdown(f"**{h.citation} · {h.heading}**")
            st.caption(f"{h.doc_title} · {h.parent_heading} · version {h.version}, "
                       f"effective {h.effective_date}")
            st.markdown(h.text)
            if h.replaces:
                st.caption(f"Replaces the older rule in {h.replaces.citation} "
                           f"(effective {h.replaces.effective_date}).")
            # Why it ranked, for the demo: keyword rank, and meaning similarity if used.
            why = [f"keyword match #{h.keyword_rank}" if h.keyword_rank else "no keyword match"]
            if h.vector_similarity is not None:
                why.append(f"meaning similarity {h.vector_similarity:.2f}")
            st.caption("Matched by: " + " · ".join(why))
