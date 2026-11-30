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

from . import llm
from .demo_answers import get_demo_answer
from .sql_guard import UnsafeQueryError, run_safe_query


def _empty(question: str) -> dict:
    return {"question": question, "summary": "", "df": None, "sql": "", "note": "",
            "truncated": False, "source": "", "error": "", "refused": False,
            "fell_back": False}


def answer_question(question: str, schema: dict, db_path: Path, use_demo: bool) -> dict:
    """Answer one question. Never raises: problems come back in out["error"]."""
    out = _empty(question)
    demo = get_demo_answer(question, schema["max_date"])

    # ---- Offline path: pre-written, tested SQL for the example questions ----
    if use_demo or not llm.is_configured():
        if demo is None:
            out["error"] = ("Demo mode can answer the five example questions. "
                            "Turn off demo mode (with Azure OpenAI configured) to ask your own.")
            return out
        result = run_safe_query(demo["sql"], db_path)
        out.update(sql=demo["sql"], df=result.df, truncated=result.truncated,
                   summary=demo["summarise"](result.df), source="Demo mode (pre-written query)")
        return out

    # ---- AI path ----
    try:
        gen = llm.question_to_sql(question, schema["text"])
    except Exception as exc:  # network, auth, quota...
        if demo is not None:
            out = answer_question(question, schema, db_path, use_demo=True)
            out["fell_back"] = True
            return out
        out["error"] = f"Couldn't reach Azure OpenAI ({type(exc).__name__}). Check `.env` or try Demo mode."
        return out

    out.update(sql=gen["sql"], note=gen["note"], source="Azure OpenAI")
    if not gen["sql"]:
        out["refused"] = True
        out["error"] = gen["note"] or "That question can't be answered from the sales data."
        return out

    # Run it. A query that breaks the safety rules is refused, never retried.
    # A safe query with a mistake (e.g. a wrong column name) gets one fix attempt.
    for attempt in range(2):
        try:
            result = run_safe_query(out["sql"], db_path)
            break
        except UnsafeQueryError as exc:
            out["refused"] = True
            out["error"] = f"Blocked by the safety check: {exc} This assistant can only read data."
            return out
        except TimeoutError as exc:
            out["error"] = f"{exc} Try a narrower question."
            return out
        except (sqlite3.Error, pd.errors.DatabaseError) as exc:
            if attempt == 1:
                out["error"] = "The assistant couldn't build a working query for that. Try rephrasing."
                return out
            try:
                gen = llm.question_to_sql(question, schema["text"], previous_error=str(exc),
                                          previous_sql=out["sql"])
            except Exception:
                out["error"] = "The assistant couldn't build a working query for that. Try rephrasing."
                return out
            out["sql"] = gen["sql"]

    out["df"], out["truncated"] = result.df, result.truncated
    try:
        out["summary"] = llm.summarise_result(question, result.df)
    except Exception:
        out["summary"] = f"Here are the results ({len(result.df)} rows)."
    return out
