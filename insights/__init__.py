"""Retail Insights Assistant: core logic (schema, safety, LLM, charts).

This package holds everything except the screen. app.py (the Streamlit UI)
imports from here, and the tests import from here too, which is why the
logic is kept out of app.py: it can be tested without starting a browser.
"""

from pathlib import Path

# Single place that defines where the database lives.
# __file__ is .../insights/__init__.py, so parent.parent is the repo root,
# and the database sits at <repo>/data/verdi_retail.db. resolve() turns it
# into an absolute path so it works no matter which folder you run from.
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "verdi_retail.db"
