"""
Shared screen pieces used by every page of the Verdi app.

app.py calls these once per rerun, before the chosen page runs:
  apply_theme()        the upscale look (fonts, colours, buttons, sidebar)
  ensure_database()    builds the sample sales database on first start
  load_azure_secrets() copies Azure settings from Streamlit secrets when deployed
  sidebar_nav()        the brand block and the grouped page menu

Pages call header() to draw the same brand line, title and rule at the top.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import streamlit as st

from insights import DB_PATH
from insights import llm

ROOT = Path(__file__).resolve().parent


def apply_theme() -> None:
    """Inject the shared CSS: serif headings, ink and navy palette, square controls."""
    # Streamlit has no styling API for most of this, so we inject a <style> block.
    # unsafe_allow_html=True lets the raw HTML/CSS through. The data-testid
    # selectors target Streamlit's own buttons, inputs, links and sidebar.
    st.markdown(
        """
        <style>
          @import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@500;600&family=Inter:wght@400;500;600&display=swap');

          :root {--ink:#1a1a1a; --navy:#1f2a44; --stone:#f5f2ec; --muted:#6b6b6b;
                 --rule:#e4dfd6; --gold:#a8854f;}
          html, body, [class*="css"], .stMarkdown, button, input {font-family:'Inter', system-ui, sans-serif;}
          .block-container {padding-top: 3rem; max-width: 1200px;}

          /* Header */
          .verdi-brand {font-family:'Cormorant Garamond', Georgia, serif; font-size:1rem;
                        letter-spacing:.32em; text-transform:uppercase; color:var(--ink);
                        font-weight:600; margin-bottom:.35rem;}
          .verdi-brand span {color:var(--gold);}
          h1.verdi-title {font-family:'Cormorant Garamond', Georgia, serif; font-size:3rem;
                          font-weight:500; letter-spacing:-.01em; color:var(--ink);
                          margin:0; padding:0; line-height:1.1;}
          .verdi-sub {color:var(--muted); font-size:1.02rem; margin:.5rem 0 1.25rem;}
          .verdi-rule {border:0; border-top:1px solid var(--rule); margin:0 0 1.5rem;}
          .verdi-label {font-size:.72rem; letter-spacing:.18em; text-transform:uppercase;
                        color:var(--muted); font-weight:600; margin-bottom:.5rem;}
          h4 {font-family:'Cormorant Garamond', Georgia, serif !important; font-weight:600 !important;
              font-size:1.6rem !important;}

          /* Answer card */
          .answer-card {background:var(--stone); border-left:3px solid var(--navy); border-radius:0;
                        padding:1.1rem 1.4rem; font-size:1.08rem; line-height:1.6; color:var(--ink);
                        margin:.5rem 0 1.25rem;}

          /* "Not sure" card: amber, so it never looks like a real answer */
          .handoff-card {background:#fbf3e2; border-left:3px solid #b7791f; border-radius:0;
                         padding:1.1rem 1.4rem; font-size:1.02rem; line-height:1.6; color:#5c3d0b;
                         margin:.5rem 0 1rem;}
          div[data-testid="stChatMessage"] .answer-card {margin:.25rem 0 .75rem;}

          /* Example buttons: outlined, square, fill navy on hover */
          div[data-testid="stButton"] button {min-height:4.2rem; width:100%; border-radius:2px;
                border:1px solid var(--ink); background:#fff; color:var(--ink); transition:all .15s;}
          div[data-testid="stButton"] button:hover {background:var(--navy); border-color:var(--navy); color:#fff;}
          div[data-testid="stButton"] button p {white-space:normal; line-height:1.3; text-align:center;
                font-size:.9rem;}

          /* Ask button and question box */
          div[data-testid="stFormSubmitButton"] button {border-radius:2px; background:var(--navy);
                border-color:var(--navy); letter-spacing:.14em; text-transform:uppercase; font-weight:600;}
          div[data-testid="stFormSubmitButton"] button:hover {background:var(--ink); border-color:var(--ink);}
          div[data-testid="stTextInput"] div[data-baseweb="input"] {border-radius:2px;}

          /* Sidebar and page menu */
          section[data-testid="stSidebar"] {border-right:1px solid var(--rule);}
          .side-brand {font-family:'Cormorant Garamond', Georgia, serif; font-size:1.35rem;
                       letter-spacing:.2em; text-transform:uppercase; font-weight:600; line-height:1.3;}
          .side-section {font-size:.68rem; letter-spacing:.18em; text-transform:uppercase;
                         color:var(--muted); font-weight:600; margin:1rem 0 .2rem;}
          div[data-testid="stPageLink"] a {border-radius:2px;}
          section[data-testid="stSidebar"] div[data-testid="stButton"] button {min-height:auto;}
          div[data-testid="stExpander"] details {border-radius:2px;}
        </style>
        """,
        unsafe_allow_html=True,
    )


def ensure_database() -> None:
    """Build the sample sales database if it isn't there yet.

    The database is not stored in git, so on a fresh deployment (e.g. Streamlit
    Community Cloud) it is built on first start.
    """
    if not DB_PATH.exists():
        with st.spinner("First start: building the sample database (about 10 seconds)..."):
            # Run generate_data.py as a separate Python process, using the same
            # Python interpreter as the app (sys.executable). check=True raises an
            # error if the script fails, so we don't carry on without data.
            subprocess.run([sys.executable, str(ROOT / "generate_data.py")], check=True)


def load_azure_secrets() -> None:
    """Copy Azure settings from Streamlit secrets into environment variables.

    llm.py reads settings from environment variables (.env locally). When
    deployed, they live in st.secrets instead, so copy each one across
    (unless already set).
    """
    try:
        for name in [*llm.REQUIRED_SETTINGS, "AZURE_OPENAI_API_VERSION", llm.EMBEDDING_SETTING]:
            if name in st.secrets and not os.getenv(name):
                os.environ[name] = str(st.secrets[name])
    except Exception:
        pass  # no secrets file locally, which is fine: .env is used instead


def sidebar_nav(sections: dict[str, list]) -> None:
    """Draw the brand block, then one labelled group of page links per section.

    `sections` is the same {section name: [st.Page, ...]} dict given to
    st.navigation, so the menu and the router can never disagree. Each page
    adds its own sidebar extras (toggles, pickers) below this menu.
    """
    with st.sidebar:
        st.markdown('<div class="side-brand">Verdi<br>Home &amp; Style</div>', unsafe_allow_html=True)
        st.caption("Off-price apparel and home · 10 Florida stores")
        for section, pages in sections.items():
            st.markdown(f'<div class="side-section">{section}</div>', unsafe_allow_html=True)
            for page in pages:
                # page_link highlights itself when it's the page being shown.
                st.page_link(page)
        st.divider()


def header(title: str, subtitle: str) -> None:
    """Brand line, page title, subtitle and a thin rule, plus the browser tab title."""
    st.set_page_config(page_title=f"{title} | Verdi Home and Style", layout="wide")
    st.markdown(
        '<div class="verdi-brand">Verdi <span>·</span> Home &amp; Style</div>'
        f'<h1 class="verdi-title">{title}</h1>'
        f'<div class="verdi-sub">{subtitle}</div>'
        '<hr class="verdi-rule">',
        unsafe_allow_html=True,
    )


@st.cache_data
def store_names() -> list[str]:
    """Store names from the sales database, e.g. 'Verdi Tampa Westshore'."""
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as con:
        return [r[0] for r in con.execute("SELECT store_name FROM stores ORDER BY store_id")]


def keep_between_pages(*keys: str) -> None:
    """Stop Streamlit forgetting these widget values when the user changes page.

    Streamlit deletes a widget's value on any run where that widget isn't
    drawn, e.g. the store picker while the Sales page is showing. Writing the
    value back to itself marks it as ours to keep. Called from app.py on
    every run, before the page draws its widgets.
    """
    for key in keys:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
