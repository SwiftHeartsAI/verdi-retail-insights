"""Retail Insights Assistant: core logic (schema, safety, LLM, charts)."""

from pathlib import Path

# Single place that defines where the database lives
DB_PATH = Path(__file__).resolve().parent.parent / "data" / "verdi_retail.db"
