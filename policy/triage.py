"""
Spot questions a person must always see, and decide who they go to.

Some questions are handed to a person even when the policies answer them,
because getting them wrong hurts someone or because the company must follow up:
harassment, pay disputes, accommodation and leave, injuries, threats and theft.

Two checks, so neither has to be perfect:
  1. Keyword patterns here (fast, predictable, easy to test and explain)
  2. The answer model also labels the topic (catches wording the patterns
     miss, e.g. "my supervisor keeps touching my shoulder")
The keyword match wins when both fire.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

STORE_MANAGER = "Store manager"
HR = "Human Resources"
LP = "Loss Prevention"


@dataclass(frozen=True)
class Topic:
    key: str
    label: str        # shown to associates and managers
    route_to: str     # who the handoff goes to
    urgent: bool      # show "call 911 if anyone is in danger" first
    patterns: tuple[str, ...]
    # Who the associate can contact directly, always shown with the handoff,
    # with the policy it comes from. Kept short and copied from the documents.
    guidance: str = ""


# Patterns are regular expressions matched against the lower-cased question.
# \b means a word boundary, so r"\bfell\b" matches "fell" but not "fellow".
TOPICS = {
    t.key: t for t in [
        Topic("harassment", "harassment or discrimination", HR, False, (
            r"harass", r"discriminat", r"retaliat", r"\bbull(y|ied|ying)\b", r"hostile",
            r"inappropriate(ly)? (touch|comment|joke)", r"touch(ed|ing)? me", r"racist", r"sexist",
            r"made a pass", r"hit on me", r"uncomfortable around",
        ), "You can also go straight to Human Resources at hr@verdihomeandstyle.example, or the "
           "confidential Verdi Ethics Line at 1-800-555-0142 (24 hours, anonymous if you prefer). "
           "You don't have to report to the person involved. (Associate handbook §1.3)"),
        Topic("pay", "a pay or timecard concern", HR, False, (
            r"pay ?check", r"\bpayroll\b", r"\bunderpaid\b", r"\bwages?\b", r"\bovertime\b",
            r"(get|be|got|was|wasn't|not|been) paid", r"\bmy pay\b", r"missing (hours|pay)",
            r"pay (rate|raise|discrepancy)", r"\braise\b",
        ), "Human Resources handles pay questions: hr@verdihomeandstyle.example or "
           "1-800-555-0137. (Scheduling and time off §4.4)"),
        Topic("accommodation", "an accommodation or leave request", HR, False, (
            r"accommodat", r"\bmy (disability|medical|pregnancy|condition)\b", r"\bpregnan",
            r"medical leave", r"\bfmla\b", r"doctor'?s note", r"religious", r"leave of absence",
        ), "Human Resources handles accommodations and leave: hr@verdihomeandstyle.example or "
           "1-800-555-0137. (Associate handbook §6.1)"),
        Topic("injury", "an injury", STORE_MANAGER, True, (
            r"\bhurt\b", r"\binjur", r"\bslipped\b", r"\btripped\b", r"\bfell\b", r"\bfallen\b",
            r"\bbleeding\b", r"\bambulance\b", r"\bunconscious\b", r"cut (myself|my)",
        ), "If anyone is seriously hurt, call 911 now, then call the manager on duty to the area. "
           "(Safety and incidents §2.1)"),
        Topic("threat", "a threat or violence", LP, True, (
            r"\bweapon", r"\bgun\b", r"\bknife\b", r"\bthreat", r"\brobb", r"\battack",
            r"\bfight(ing)?\b", r"\bpunch(ed)?\b", r"\bassault",
        ), "If anyone threatens violence or shows a weapon, do what they ask, stay calm, and call "
           "911 as soon as it's safe. Then call the manager on duty. (Loss prevention §2.4)"),
        Topic("theft", "possible theft", LP, False, (
            r"shoplift", r"\bsteal", r"\bstole\b", r"\btheft\b", r"\bconceal",
        ), "Never chase, touch, block or accuse anyone. Stay at a safe distance, offer service, "
           "and call \"Code Verde to the front\". (Loss prevention §2.1, §2.2)"),
    ]
}


def detect_topic(question: str) -> Topic | None:
    """The first sensitive topic whose patterns match the question, or None."""
    q = question.lower()
    for topic in TOPICS.values():
        if any(re.search(p, q) for p in topic.patterns):
            return topic
    return None


def topic_from_model(key: str | None) -> Topic | None:
    """Turn the answer model's topic label into a Topic (unknown labels are ignored)."""
    return TOPICS.get((key or "").strip().lower())
