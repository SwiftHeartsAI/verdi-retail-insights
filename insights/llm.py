"""
Azure OpenAI integration.

Two small jobs for the model:
  1. question_to_sql()  - turn a plain-English question into SQLite SQL
  2. summarise_result() - describe the result table in 1-2 sentences

Settings come from .env (see .env.example). The model only ever receives
the schema, the question and (for the summary) the first few result rows.
"""

from __future__ import annotations

import json
import os
import re

import pandas as pd
from dotenv import load_dotenv

load_dotenv()

REQUIRED_SETTINGS = [
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_DEPLOYMENT",
]

SQL_SYSTEM_PROMPT = """You are a careful retail data analyst for Verdi Home and Style,
an off-price apparel and home retailer with 10 Florida stores.
Write ONE SQLite SELECT query that answers the user's question using this database:

{schema}

Rules:
- SQLite dialect only. Use strftime('%Y-%m', sale_date) for months.
- Read-only: a single SELECT (CTEs with WITH are fine). Never modify data.
- Give columns short, readable aliases in snake_case (e.g. net_revenue, month, store_name).
- Round money to 2 decimals and percentages to 1 decimal (as 12.3, not 0.123).
- Sort results in the most useful order and keep them focused (use LIMIT for "top N").
- For trends over time, return one row per period with the period column first.
- If the question cannot be answered from this data, set "sql" to "" and explain in "note".

Respond with JSON only: {{"sql": "...", "note": "one short line on any assumption made"}}"""

SUMMARY_SYSTEM_PROMPT = """You explain data to busy retail store managers and merchandisers.
Given a question and the query result, answer in one or two plain sentences.
Lead with the key number or name. Format money like $1.2M or $45.3K.
Do not mention SQL, tables or columns. Do not invent numbers that are not in the data."""


class LLMNotConfigured(RuntimeError):
    """Raised when Azure OpenAI settings are missing from .env."""


def missing_settings() -> list[str]:
    return [name for name in REQUIRED_SETTINGS if not os.getenv(name)]


def is_configured() -> bool:
    return not missing_settings()


def _client():
    """Create the Azure OpenAI client (imported lazily so demo mode needs no key)."""
    if not is_configured():
        raise LLMNotConfigured("Missing settings: " + ", ".join(missing_settings()))
    from openai import AzureOpenAI

    return AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        timeout=30,
    )


def _chat(messages: list[dict], want_json: bool = False) -> str:
    """Send a chat request. Falls back gracefully for models that reject
    temperature or JSON mode (some reasoning models do)."""
    from openai import BadRequestError

    client = _client()
    kwargs = {"model": os.environ["AZURE_OPENAI_DEPLOYMENT"], "messages": messages}
    attempts = [
        {"temperature": 0, **({"response_format": {"type": "json_object"}} if want_json else {})},
        {},  # plain request if the first one is rejected
    ]
    last_error = None
    for extra in attempts:
        try:
            response = client.chat.completions.create(**kwargs, **extra)
            return response.choices[0].message.content or ""
        except BadRequestError as exc:
            last_error = exc
    raise last_error


def _parse_json(text: str) -> dict:
    """Read the model's JSON reply, tolerating ```json fences."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("The model did not return JSON.")
    return json.loads(match.group(0))


def question_to_sql(question: str, schema_text: str, previous_error: str | None = None,
                    previous_sql: str | None = None) -> dict:
    """Ask the model for SQL. If a previous attempt failed, include the error
    so the model can correct itself (we allow one retry)."""
    messages = [
        {"role": "system", "content": SQL_SYSTEM_PROMPT.format(schema=schema_text)},
        {"role": "user", "content": question},
    ]
    if previous_error:
        messages += [
            {"role": "assistant", "content": json.dumps({"sql": previous_sql or ""})},
            {"role": "user", "content": f"That query failed with: {previous_error}\nPlease fix it."},
        ]
    result = _parse_json(_chat(messages, want_json=True))
    return {"sql": (result.get("sql") or "").strip(), "note": result.get("note", "")}


def summarise_result(question: str, df: pd.DataFrame, max_rows: int = 50) -> str:
    """Turn the first rows of the result into a 1-2 sentence answer."""
    if df.empty:
        return "No matching sales were found for that question."
    preview = df.head(max_rows).to_csv(index=False)
    messages = [
        {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
        {"role": "user", "content": f"Question: {question}\n\nResult ({len(df)} rows, first {min(len(df), max_rows)} shown):\n{preview}"},
    ]
    return _chat(messages).strip()
