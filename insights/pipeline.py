"""
The end-to-end flow for one question, kept separate from the UI so it can be tested.

  question -> SQL (Azure OpenAI, or pre-written in demo mode)
           -> safety check -> read-only run with limits
           -> plain-English summary
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

# Relative imports (the leading dot) mean "from this same package".
from . import llm
from .demo_answers import get_demo_answer
from .sql_guard import UnsafeQueryError, run_safe_query


def _empty(question: str) -> dict:
    """A blank result with every key the UI expects, so app.py never has to
    check whether a key exists. Each path below fills in what it knows."""
    return {"question": question,
            "summary": "",       # the 1-2 sentence answer
            "df": None,          # the result table (pandas DataFrame)
            "sql": "",           # the query that was run (shown to the user)
            "note": "",          # the model's stated assumption, if any
            "truncated": False,  # True if more than MAX_ROWS rows existed
            "source": "",        # "Azure OpenAI" or "Demo mode ..."
            "error": "",         # message to show instead of an answer
            "refused": False,    # True = blocked or declined (shown as a warning)
            "fell_back": False}  # True = Azure failed, demo answer used instead


def answer_question(question: str, schema: dict, db_path: Path, use_demo: bool) -> dict:
    """Answer one question. Never raises: problems come back in out["error"]."""
    out = _empty(question)
    # Look up a pre-written answer now; it's None unless this is one of the
    # five example questions. Used by demo mode and as the outage fallback.
    demo = get_demo_answer(question, schema["max_date"])

    # ---- Offline path: pre-written, tested SQL for the example questions ----
    if use_demo or not llm.is_configured():
        if demo is None:
            out["error"] = ("Demo mode can answer the five example questions. "
                            "Turn off demo mode (with Azure OpenAI configured) to ask your own.")
            return out
        # Demo SQL still goes through the same safety layer as AI-written SQL.
        result = run_safe_query(demo["sql"], db_path)
        out.update(sql=demo["sql"], df=result.df, truncated=result.truncated,
                   # demo["summarise"] is a function that writes the sentence
                   # from the actual result rows, so the numbers are real.
                   summary=demo["summarise"](result.df), source="Demo mode (pre-written query)")
        return out

    # ---- AI path ----
    # Step 1: ask the model to write SQL.
    try:
        gen = llm.question_to_sql(question, schema["text"])
    except Exception as exc:  # network, auth, quota...
        # If Azure can't be reached but we have a pre-written answer, use it
        # (calling this same function again in demo mode) and flag it so the
        # UI can tell the user.
        if demo is not None:
            out = answer_question(question, schema, db_path, use_demo=True)
            out["fell_back"] = True
            return out
        # type(exc).__name__ gives a short label like "APIConnectionError"
        # without exposing details such as the endpoint or key.
        out["error"] = f"Couldn't reach Azure OpenAI ({type(exc).__name__}). Check `.env` or try Demo mode."
        return out

    out.update(sql=gen["sql"], note=gen["note"], source="Azure OpenAI")
    # Empty SQL means the model decided the data can't answer the question
    # (e.g. "what's the weather?"). Its note explains why.
    if not gen["sql"]:
        out["refused"] = True
        out["error"] = gen["note"] or "That question can't be answered from the sales data."
        return out

    # Step 2: run it. A query that breaks the safety rules is refused, never retried.
    # A safe query with a mistake (e.g. a wrong column name) gets one fix attempt.
    for attempt in range(2):  # attempt is 0, then 1
        try:
            result = run_safe_query(out["sql"], db_path)
            break  # success: leave the loop with `result` set
        except UnsafeQueryError as exc:
            # Never ask the model to "fix" an unsafe query: that would just
            # help it find a way round the rules.
            out["refused"] = True
            out["error"] = f"Blocked by the safety check: {exc} This assistant can only read data."
            return out
        except TimeoutError as exc:
            out["error"] = f"{exc} Try a narrower question."
            return out
        except (sqlite3.Error, pd.errors.DatabaseError) as exc:
            # A normal SQL error. On the second failure, give up politely.
            if attempt == 1:
                out["error"] = "The assistant couldn't build a working query for that. Try rephrasing."
                return out
            # First failure: send the error back to the model for a corrected
            # query, then loop round to run (and safety-check) the new one.
            try:
                gen = llm.question_to_sql(question, schema["text"], previous_error=str(exc),
                                          previous_sql=out["sql"])
            except Exception:
                out["error"] = "The assistant couldn't build a working query for that. Try rephrasing."
                return out
            out["sql"] = gen["sql"]

    # Step 3: store the rows and ask the model for a plain-English answer.
    out["df"], out["truncated"] = result.df, result.truncated
    try:
        out["summary"] = llm.summarise_result(question, result.df)
    except Exception:
        # If the summary call fails we still have the table and chart, so show
        # a simple fallback sentence instead of an error.
        out["summary"] = f"Here are the results ({len(result.df)} rows)."
    return out
