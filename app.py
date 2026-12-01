"""
Verdi Home and Style: Retail Insights Assistant and Store Associate Assistant.

This file is the app's front door. It doesn't draw a page itself; on every
rerun it:
  1. applies the shared look and makes sure the data and Azure settings exist
  2. lists the pages, grouped by who uses them
  3. draws the sidebar menu and runs whichever page the user picked

The pages live in app_pages/ (not "pages/", a folder name Streamlit treats
specially). Shared screen pieces live in ui.py, and the logic in insights/.

Run:  streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

import ui
from policy.store import open_count

# Full-width layout. Each page sets its own browser tab title in ui.header().
st.set_page_config(page_title="Verdi Home and Style", layout="wide")

ui.apply_theme()
ui.ensure_database()
ui.load_azure_secrets()
# The demo role and store chosen on one Store team page carry over to the others.
ui.keep_between_pages("demo_role", "store")

# The number of open handoffs shows next to Manager inbox in the menu.
open_handoffs = open_count()

# Every page, grouped into sidebar sections. url_path is the page's address
# (e.g. /policy), so a page can be bookmarked or linked to directly.
# Icons are Google Material Symbols, which Streamlit has built in.
SECTIONS = {
    "Merchandising": [
        st.Page("app_pages/sales_insights.py", title="Sales insights",
                icon=":material/bar_chart:", url_path="sales", default=True),
    ],
    "Store team": [
        st.Page("app_pages/policy_assistant.py", title="Ask store policy",
                icon=":material/help:", url_path="policy"),
        st.Page("app_pages/manager_inbox.py",
                title=f"Manager inbox ({open_handoffs})" if open_handoffs else "Manager inbox",
                icon=":material/inbox:", url_path="inbox"),
        st.Page("app_pages/assistant_insights.py", title="Assistant insights",
                icon=":material/monitoring:", url_path="assistant-insights"),
    ],
}

# position="hidden" turns off Streamlit's built-in menu so ui.sidebar_nav can
# draw our own: brand block first, then the labelled sections.
page = st.navigation(SECTIONS, position="hidden")
ui.sidebar_nav(SECTIONS)
page.run()
