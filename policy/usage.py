"""
Usage numbers for the Assistant insights page, from the question log.

load_questions() reads every logged question (with its handoff, if any) into
a pandas table. The small functions below each answer one question a store
or operations manager would ask:

  summary()            how many questions, how many answered without a person
  daily_counts()       questions per day, answered vs handed off
  topics()             which policies people ask about most
  handoff_reasons()    why questions went to a person
  unanswered()         questions the policies don't cover, most frequent first
  flagged_gaps()       questions managers marked "the documents should cover this"
  by_store()           questions and handoff rate per store
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from policy import store as records

COLUMNS = ["id", "created_at", "store", "role", "question", "status", "confidence", "topic",
           "reason", "cited", "handoff_id", "source", "elapsed_ms", "sample",
           "route_to", "handoff_status", "doc_gap"]


def load_questions(path: Path = records.STORE_PATH, *, days: int | None = None,
                   store: str | None = None, include_sample: bool = True,
                   now: datetime | None = None) -> pd.DataFrame:
    """Every logged question in the period, joined with its handoff."""
    if not path.exists():
        return pd.DataFrame(columns=[*COLUMNS, "handed_off"])
    sql = """
        SELECT q.id, q.created_at, q.store, q.role, q.question, q.status, q.confidence, q.topic,
               q.reason, q.cited, q.handoff_id, q.source, q.elapsed_ms, q.sample,
               h.route_to, h.status AS handoff_status, h.doc_gap
        FROM questions q LEFT JOIN handoffs h ON h.id = q.handoff_id
        WHERE 1 = 1
    """
    params: list = []
    if days is not None:
        since = (now or datetime.now()) - timedelta(days=days)
        sql += " AND q.created_at >= ?"
        params.append(since.isoformat(timespec="seconds"))
    if store:
        sql += " AND q.store = ?"
        params.append(store)
    if not include_sample:
        sql += " AND q.sample = 0"
    with records._db(path) as con:
        df = pd.read_sql_query(sql, con, params=params)
    df["created_at"] = pd.to_datetime(df["created_at"])
    df["cited"] = df["cited"].apply(lambda s: json.loads(s) if s else [])
    df["handed_off"] = df["handoff_id"].notna()
    df["doc_gap"] = df["doc_gap"].fillna(0).astype(bool)
    return df


def document_of(citation: str) -> str:
    """'Returns policy §4.1' -> 'Returns policy'; 'Opening and closing, introduction' too."""
    return citation.split(" §")[0].split(", introduction")[0]


def summary(df: pd.DataFrame) -> dict:
    total = len(df)
    handed = int(df["handed_off"].sum()) if total else 0
    open_ = int((df["handoff_status"] == records.OPEN).sum()) if total else 0
    return {
        "questions": total,
        "answered_alone": total - handed,
        "answered_alone_rate": (total - handed) / total if total else None,
        "handed_off": handed,
        "handoff_rate": handed / total if total else None,
        "open_handoffs": open_,
        "avg_seconds": round(float(df["elapsed_ms"].mean()) / 1000, 1) if total else None,
        "stores": int(df["store"].nunique()) if total else 0,
    }


def daily_counts(df: pd.DataFrame) -> pd.DataFrame:
    """One row per day and outcome: date, outcome ('Answered' / 'Handed off'), questions."""
    if df.empty:
        return pd.DataFrame(columns=["date", "outcome", "questions"])
    d = df.assign(date=df["created_at"].dt.normalize(),
                  outcome=df["handed_off"].map({True: "Handed off", False: "Answered"}))
    out = d.groupby(["date", "outcome"]).size().reset_index(name="questions")
    # Fill days with no questions of a kind with 0, so the chart has no gaps.
    days = pd.date_range(out["date"].min(), out["date"].max(), freq="D")
    full = pd.MultiIndex.from_product([days, ["Answered", "Handed off"]], names=["date", "outcome"])
    return out.set_index(["date", "outcome"]).reindex(full, fill_value=0).reset_index()


def topics(df: pd.DataFrame) -> pd.DataFrame:
    """Questions per policy document (first cited), plus 'Not covered by a policy'."""
    if df.empty:
        return pd.DataFrame(columns=["topic", "questions"])
    first = df["cited"].apply(lambda c: document_of(c[0]) if c else "Not covered by a policy")
    return (first.value_counts().rename_axis("topic").reset_index(name="questions"))


def handoff_reasons(df: pd.DataFrame) -> pd.DataFrame:
    """Handoffs grouped by plain-English reason and team."""
    h = df[df["handed_off"]]
    if h.empty:
        return pd.DataFrame(columns=["reason", "team", "handoffs"])
    return (h.assign(reason=h["reason"].map(lambda r: records.REASONS.get(r, r or "Asked for a person")),
                     team=h["route_to"])
            .groupby(["reason", "team"]).size().reset_index(name="handoffs")
            .sort_values("handoffs", ascending=False, ignore_index=True))


def unanswered(df: pd.DataFrame, limit: int = 10) -> pd.DataFrame:
    """Questions shown no answer (low confidence), most frequent first."""
    low = df[df["confidence"] == "low"]
    if low.empty:
        return pd.DataFrame(columns=["question", "times_asked", "stores", "last_asked", "flagged_gap"])
    g = low.groupby("question").agg(times_asked=("id", "size"), stores=("store", "nunique"),
                                    last_asked=("created_at", "max"), flagged_gap=("doc_gap", "any"))
    return g.sort_values(["times_asked", "last_asked"], ascending=False).head(limit).reset_index()


def flagged_gaps(df: pd.DataFrame) -> pd.DataFrame:
    """Questions a manager marked as a policy gap, with how often each came up."""
    gaps = df[df["doc_gap"]]
    if gaps.empty:
        return pd.DataFrame(columns=["question", "times_flagged"])
    return (gaps.groupby("question").size().sort_values(ascending=False)
            .rename_axis("question").reset_index(name="times_flagged"))


def most_cited(df: pd.DataFrame, limit: int = 8) -> pd.DataFrame:
    cited = df["cited"].explode().dropna()
    if cited.empty:
        return pd.DataFrame(columns=["section", "times_cited"])
    return cited.value_counts().head(limit).rename_axis("section").reset_index(name="times_cited")


def by_store(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["store", "questions", "handoff_rate", "open_handoffs"])
    g = df.groupby("store").agg(questions=("id", "size"), handed=("handed_off", "sum"),
                                open_handoffs=("handoff_status", lambda s: (s == records.OPEN).sum()))
    g["handoff_rate"] = g["handed"] / g["questions"] * 100
    return (g.drop(columns="handed").sort_values("questions", ascending=False).reset_index()
            [["store", "questions", "handoff_rate", "open_handoffs"]])
