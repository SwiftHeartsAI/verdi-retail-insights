"""Store Associate Assistant: core logic (policy documents, search, answers, handoffs).

The sibling of the insights package. The Streamlit pages in app_pages/ import
from here, and the tests do too, so the logic can be tested without a browser.
"""

from pathlib import Path

# The synthetic Verdi policy documents, one Markdown file each.
# __file__ is .../policy/__init__.py, so parent.parent is the repo root.
POLICY_DIR = Path(__file__).resolve().parent.parent / "docs" / "policies"
