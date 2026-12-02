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

# Read .env (if there is one) into environment variables when this module is
# imported. Values already set in the environment are not overwritten.
load_dotenv()

# The embedding deployment that policy search uses on every question (see the
# Embeddings section below).
EMBEDDING_SETTING = "AZURE_OPENAI_EMBEDDING_DEPLOYMENT"

# Without these four the app can't call Azure, so it runs in demo mode.
# (AZURE_OPENAI_API_VERSION is optional and has a default below.)
REQUIRED_SETTINGS = [
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_DEPLOYMENT",
    EMBEDDING_SETTING,
]

# Instructions for writing SQL. {schema} is filled in with the text from
# schema.py. The doubled braces {{ }} at the end are literal braces in the
# final prompt (single braces would be treated as a placeholder by .format()).
# Asking for JSON with "sql" and "note" makes the reply easy to read in code
# and gives the model a clean way to decline ("sql": "").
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

# Instructions for the plain-English answer. "Do not invent numbers" reduces
# the risk of the model making up figures that aren't in the result.
SUMMARY_SYSTEM_PROMPT = """You explain data to busy retail store managers and merchandisers.
Given a question and the query result, answer in one or two plain sentences.
Lead with the key number or name. Format money like $1.2M or $45.3K.
Do not mention SQL, tables or columns. Do not invent numbers that are not in the data."""


class LLMNotConfigured(RuntimeError):
    """Raised when Azure OpenAI settings are missing from .env."""


def missing_settings() -> list[str]:
    """Names of required settings that are not set (empty list = all set)."""
    return [name for name in REQUIRED_SETTINGS if not os.getenv(name)]


def is_configured() -> bool:
    """True when every required Azure setting is present."""
    return not missing_settings()


def _client():
    """Create the Azure OpenAI client (imported lazily so demo mode needs no key)."""
    if not is_configured():
        raise LLMNotConfigured("Missing settings: " + ", ".join(missing_settings()))
    # Imported here rather than at the top of the file, so the rest of the
    # app (and demo mode) works even before Azure is set up.
    from openai import AzureOpenAI

    return AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        timeout=30,  # seconds; don't leave the user waiting forever
    )


def _chat(messages: list[dict], want_json: bool = False) -> str:
    """Send a chat request. Falls back gracefully for models that reject
    temperature or JSON mode (some reasoning models do)."""
    from openai import BadRequestError

    client = _client()
    # On Azure, "model" is the name of your deployment, not the model family.
    kwargs = {"model": os.environ["AZURE_OPENAI_DEPLOYMENT"], "messages": messages}
    # Two attempts, best settings first:
    #   1. temperature 0 (most predictable output) and, if wanted, JSON mode
    #      (the API guarantees the reply is valid JSON).
    #   2. no extra settings, for models that reject those options.
    # The ** spreads a dict into keyword arguments; the inner expression adds
    # response_format only when want_json is True.
    attempts = [
        {"temperature": 0, **({"response_format": {"type": "json_object"}} if want_json else {})},
        {},  # plain request if the first one is rejected
    ]
    last_error = None
    for extra in attempts:
        try:
            response = client.chat.completions.create(**kwargs, **extra)
            # The reply text, or "" if the model returned nothing.
            return response.choices[0].message.content or ""
        except BadRequestError as exc:
            # Only "bad request" (e.g. unsupported option) triggers the retry.
            # Network or login errors are not caught here; they go to the caller.
            last_error = exc
    raise last_error


def _parse_json(text: str) -> dict:
    """Read the model's JSON reply, tolerating ```json fences."""
    # Find the first "{" through the last "}" (DOTALL lets . match newlines),
    # which skips any extra text or ``` markers the model put around it.
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("The model did not return JSON.")
    return json.loads(match.group(0))


def question_to_sql(question: str, schema_text: str, previous_error: str | None = None,
                    previous_sql: str | None = None) -> dict:
    """Ask the model for SQL. If a previous attempt failed, include the error
    so the model can correct itself (we allow one retry)."""
    # A chat is a list of messages. "system" sets the rules; "user" is the question.
    messages = [
        {"role": "system", "content": SQL_SYSTEM_PROMPT.format(schema=schema_text)},
        {"role": "user", "content": question},
    ]
    if previous_error:
        # Replay the conversation as if the model had answered with the broken
        # query, then tell it what went wrong. Seeing its own mistake plus the
        # SQLite error message usually lets it fix things like a wrong column.
        messages += [
            {"role": "assistant", "content": json.dumps({"sql": previous_sql or ""})},
            {"role": "user", "content": f"That query failed with: {previous_error}\nPlease fix it."},
        ]
    result = _parse_json(_chat(messages, want_json=True))
    # .get() with defaults so a missing key doesn't crash; "or ''" also turns
    # a null "sql" into an empty string.
    return {"sql": (result.get("sql") or "").strip(), "note": result.get("note", "")}


def summarise_result(question: str, df: pd.DataFrame, max_rows: int = 50) -> str:
    """Turn the first rows of the result into a 1-2 sentence answer."""
    # No rows: answer directly without calling the model.
    if df.empty:
        return "No matching sales were found for that question."
    # Only the first max_rows rows go to the model (data minimisation, and it
    # keeps the request small). CSV is a compact format models read well.
    preview = df.head(max_rows).to_csv(index=False)
    messages = [
        {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
        # Tell the model the total row count so it knows if it's seeing only part.
        {"role": "user", "content": f"Question: {question}\n\nResult ({len(df)} rows, first {min(len(df), max_rows)} shown):\n{preview}"},
    ]
    return _chat(messages).strip()


# --------------------------------------------------------------------------
# Embeddings (used by the Store Associate Assistant's policy search)
# --------------------------------------------------------------------------
# An embedding turns text into a list of numbers so that texts with similar
# meaning end up close together, e.g. "money back" lands near "refund". It
# needs a separate Azure deployment of an embedding model (for example
# text-embedding-3-small), named by EMBEDDING_SETTING, which is required.
# Policy search uses keywords only when Azure isn't set up at all (offline mode).


def embeddings_configured() -> bool:
    """True when Azure is set up (the embedding deployment is one of the required settings)."""
    return is_configured()


def embedding_model() -> str:
    """The embedding deployment name ("" when not configured)."""
    return os.getenv(EMBEDDING_SETTING, "")


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Return one embedding (list of floats) per text, in the same order."""
    if not embeddings_configured():
        raise LLMNotConfigured(f"Missing setting: {EMBEDDING_SETTING}")
    client = _client()
    vectors: list[list[float]] = []
    # Send in batches of 64 to keep each request small.
    for i in range(0, len(texts), 64):
        response = client.embeddings.create(model=embedding_model(), input=texts[i:i + 64])
        vectors += [item.embedding for item in response.data]
    return vectors
