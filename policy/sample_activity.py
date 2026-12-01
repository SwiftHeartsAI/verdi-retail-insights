"""
Generate four weeks of sample Store Associate Assistant activity for the demo.

A fresh install (or the deployed app) has an empty question log, so the usage
reports would be blank. This writes realistic, clearly labelled sample rows:
questions across the 10 stores, mostly answered, some handed off, a few policy
gaps that keep coming up, and manager replies. Every row has sample = 1 and
source = "Sample data", so it can be shown as sample data and removed in one go.

Nothing here calls Azure. The questions, cited sections and outcomes are
written by hand to match what the real assistant does with the Verdi policies.
"""

from __future__ import annotations

import json
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from insights import DB_PATH
from policy import store as records
from policy.triage import HR, LP, STORE_MANAGER

SAMPLE_SOURCE = "Sample data"

# (question, cited sections, weight). Weight = how often it comes up.
ANSWERED = [
    ("How long does a customer have to get a price adjustment?", ["Policy update memo §2.1"], 9),
    ("What's the return window with a receipt?", ["Returns policy §1.1"], 8),
    ("Customer lost their receipt. What can they get back?", ["Returns policy §2.1", "Returns policy §2.2"], 7),
    ("Can a customer return a Final Sale item?", ["Returns policy §3.1"], 6),
    ("When's the last day to return holiday gifts?", ["Policy update memo §3.1"], 6),
    ("How much is the associate discount?", ["Associate handbook §4.1"], 5),
    ("When should I call for a cash drop?", ["Cash handling §3.1"], 4),
    ("My drawer is $8 short at count-out. What do I do?", ["Cash handling §4.2"], 4),
    ("How far ahead are schedules posted?", ["Scheduling and time off §1.1"], 4),
    ("How do I swap a shift with someone?", ["Scheduling and time off §1.3"], 4),
    ("How do I request time off?", ["Scheduling and time off §3.1"], 4),
    ("Can a customer exchange for a different size without a receipt?", ["Returns policy §5.1"], 3),
    ("Do we price match other stores?", ["Returns policy §4.2"], 3),
    ("Can I wear sneakers on the sales floor?", ["Associate handbook §3.2"], 3),
    ("What do prices ending in .97 mean?", ["Receiving and processing §3.2"], 3),
    ("How many items can a customer take into a fitting room?", ["Loss prevention §1.2"], 3),
    ("How long can we hold an item at the register?", ["Customer service §2.1"], 3),
    ("A $50 bill failed the counterfeit pen. What do I say?", ["Cash handling §2.2"], 3),
    ("Who decides if we close for the hurricane?", ["Opening and closing §4.1"], 3),
    ("What time do I arrive for an opening shift?", ["Opening and closing §2.1"], 2),
    ("What are the store hours on Sunday?", ["Opening and closing, introduction"], 2),
]
# Answered, but only partly covered: shown with "confirm with your manager".
MEDIUM = [
    ("Customer wants to return a lamp without the box", ["Returns policy §1.3"], 2),
    ("Can I take my break right at the start of my shift?", ["Scheduling and time off §2.1"], 2),
    ("Customer has a gift receipt and wants cash back", ["Returns policy §1.4"], 2),
]
# Not covered by any policy: handed to the store manager. These repeat, which
# is the point: the insights page shows them as gaps in the documents.
GAPS = [
    ("Can we take returns for online orders?", 5, True,
     "Verdi doesn't sell online, so there's nothing to return here. Check the receipt is ours."),
    ("Where are associates supposed to park?", 4, True,
     "Park at the far end of the lot, past the cart corral, so customers get the close spots."),
    ("Can I wear a hat or cap at work?", 3, True,
     "Plain caps are fine in receiving. Not on the sales floor."),
    ("Do we offer gift wrapping?", 3, False, "No gift wrapping, but we sell gift bags at register 1."),
    ("Can I bring my dog to work?", 2, False, "Only service animals, sorry!"),
    ("What's the Wi-Fi password for the break room?", 2, False, "It's on the board by the time clock."),
]
# Sensitive topics: always sent to a person. (question, topic, team, cited or [], weight)
SENSITIVE = [
    ("Can I get paid for staying late after close?", "pay", HR, ["Scheduling and time off §4.3"], 3),
    ("My paycheck is missing hours from last week", "pay", HR, [], 2),
    ("A customer slipped by the entrance, what do I do?", "injury", STORE_MANAGER, ["Safety and incidents §2.1"], 2),
    ("I cut my hand on a box cutter", "injury", STORE_MANAGER, ["Safety and incidents §3.1"], 1),
    ("Someone is putting items in their bag in handbags", "theft", LP, ["Loss prevention §2.2"], 2),
    ("A coworker keeps making comments about my body", "harassment", HR, ["Associate handbook §1.3"], 1),
    ("I need light duty after my surgery next month", "accommodation", HR, [], 1),
]
# Answers that failed the accuracy check: hidden and handed off.
FAILED_CHECK = [
    ("My drawer is $3 short. Do I need to report it?", ["Cash handling §4.2"], 2),
]

SENSITIVE_REPLY = "Thanks for raising this. I've followed up with you directly."


def _store_names() -> list[str]:
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as con:
        return [r[0] for r in con.execute("SELECT store_name FROM stores ORDER BY store_id")]


def _scenarios() -> list[tuple[dict, int]]:
    """Every scenario as (details, weight)."""
    out = []
    for q, cited, w in ANSWERED:
        out.append(({"question": q, "status": "answered", "confidence": "high", "cited": cited}, w * 2))
    for q, cited, w in MEDIUM:
        out.append(({"question": q, "status": "answered", "confidence": "medium", "cited": cited}, w))
    for q, w, gap, reply in GAPS:
        out.append(({"question": q, "status": "not_found", "confidence": "low", "cited": [],
                     "reason": "model_not_found", "route": STORE_MANAGER, "reply": reply, "gap": gap}, w))
    for q, topic, team, cited, w in SENSITIVE:
        out.append(({"question": q, "status": "answered" if cited else "not_found",
                     "confidence": "high" if cited else "low", "cited": cited, "topic": topic,
                     "reason": topic, "route": team, "reply": SENSITIVE_REPLY}, w))
    for q, cited, w in FAILED_CHECK:
        out.append(({"question": q, "status": "answered", "confidence": "low", "cited": [],
                     "searched": cited, "reason": "failed_check", "route": STORE_MANAGER,
                     "reply": "Only variances over $5 need reporting. Note it on your count sheet."}, w))
    return out


def _random_time(rng: random.Random, now: datetime, days: int) -> datetime:
    """A time in the last `days` days, during store hours, busier at weekends."""
    while True:
        day = now - timedelta(days=rng.randrange(days))
        weight = 1.6 if day.weekday() >= 4 else 1.0  # Friday to Sunday are busier
        if rng.random() * 1.6 <= weight:
            break
    t = day.replace(hour=rng.randint(9, 20), minute=rng.randrange(60), second=rng.randrange(60),
                    microsecond=0)
    return min(t, now - timedelta(minutes=5))


def add_sample_activity(path: Path = records.STORE_PATH, *, days: int = 28, per_day: int = 15,
                        seed: int = 7, now: datetime | None = None,
                        stores: list[str] | None = None) -> dict:
    """Write sample questions and handoffs. Returns how many of each were added."""
    rng = random.Random(seed)  # fixed seed: the same sample every time
    now = now or datetime.now().replace(microsecond=0)
    stores = stores or _store_names()
    scenarios = _scenarios()
    details, weights = zip(*scenarios)
    picks = rng.choices(details, weights=weights, k=days * per_day)
    rows = sorted(((_random_time(rng, now, days), rng.choice(stores), s) for s in picks),
                  key=lambda r: r[0])

    n_handoffs = 0
    with records._db(path) as con:
        for when, store, s in rows:
            handoff_id = None
            if s.get("route"):
                # Handoffs from the last two days are still open; older ones were answered.
                answered = now - when > timedelta(hours=48)
                replied_at = when + timedelta(hours=rng.randint(1, 8)) if answered else None
                cur = con.execute(
                    "INSERT INTO handoffs (created_at, session_id, store, role, question, route_to,"
                    " reason, detail, bot_answer, sections, status, reply, replied_by, replied_at,"
                    " doc_gap, sample) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                    (when.isoformat(), "sample", store, "associate", s["question"], s["route"],
                     s["reason"], "", "", json.dumps(s.get("searched", s["cited"])),
                     records.ANSWERED if answered else records.OPEN,
                     s["reply"] if answered else None, s["route"] if answered else None,
                     replied_at.isoformat() if replied_at else None,
                     int(answered and s.get("gap", False))),
                )
                handoff_id = cur.lastrowid
                n_handoffs += 1
            con.execute(
                "INSERT INTO questions (created_at, session_id, store, role, question, status,"
                " confidence, topic, reason, cited, handoff_id, source, elapsed_ms, sample)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                (when.isoformat(), "sample", store, "associate", s["question"], s["status"],
                 s["confidence"], s.get("topic"), s.get("reason", ""), json.dumps(s["cited"]),
                 handoff_id, SAMPLE_SOURCE, rng.randint(1400, 4200)),
            )
    return {"questions": len(rows), "handoffs": n_handoffs}


def has_sample_activity(path: Path = records.STORE_PATH) -> bool:
    with records._db(path) as con:
        return con.execute("SELECT 1 FROM questions WHERE sample = 1 LIMIT 1").fetchone() is not None


def remove_sample_activity(path: Path = records.STORE_PATH) -> None:
    """Delete every sample row. Real questions and handoffs are untouched."""
    with records._db(path) as con:
        con.execute("DELETE FROM questions WHERE sample = 1")
        con.execute("DELETE FROM handoffs WHERE sample = 1")
