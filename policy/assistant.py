"""
The Store Associate Assistant's decision for one question: answer, answer with
a caveat, or hand off to a person.

respond() runs these steps:
  1. answer.py searches the policies and writes a cited answer (or not_found)
  2. verify.py checks the written answer against its cited sections
  3. triage.py looks for sensitive topics that a person must always see
  4. The confidence level decides what happens:

     high    the sections fully answer it and the check passed -> answer
     medium  partly answered, offline, or the check couldn't run
             -> answer plus "confirm with your manager"
     low     not found, or the answer failed the check -> no answer, hand off

     A sensitive topic always creates a handoff too, whatever the confidence,
     and injuries or threats show "call 911 if anyone is in danger" first.
  5. The question (and any handoff) is saved for the Manager inbox and the
     Assistant insights page.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from policy import store as records
from policy.answer import ANSWERED, NOT_FOUND, OFFLINE, Answer, answer_question
from policy.triage import STORE_MANAGER, Topic, detect_topic, topic_from_model
from policy.verify import Check, verify_answer

HIGH, MEDIUM, LOW = "high", "medium", "low"


@dataclass
class Response:
    answer: Answer
    confidence: str                         # HIGH, MEDIUM or LOW
    topic: Topic | None = None              # sensitive topic, if any
    check: Check | None = None              # the accuracy check, if it ran
    handoff: records.Handoff | None = None  # the ticket created, if any
    question_id: int | None = None          # row in the questions log
    elapsed: float = 0.0

    @property
    def show_answer(self) -> bool:
        """Low-confidence answers are never shown."""
        return self.confidence != LOW and self.answer.status in (ANSWERED, OFFLINE)

    @property
    def urgent(self) -> bool:
        return bool(self.topic and self.topic.urgent)


def decide_confidence(answer: Answer, check: Check | None, checked: bool) -> tuple[str, str]:
    """(confidence, reason). checked = whether the accuracy check was attempted."""
    if answer.status == NOT_FOUND:
        return LOW, answer.reason
    if answer.status == OFFLINE:
        return MEDIUM, ""            # policy text shown as is, nobody judged the fit
    if check is not None and not check.supported:
        return LOW, "failed_check"
    if answer.model_confidence == MEDIUM or (checked and check is None):
        return MEDIUM, ""
    return HIGH, ""


def respond(question: str, *, role: str = "associate", store: str | None = None,
            session_id: str | None = None, history: list[str] | None = None,
            use_llm: bool = True, verify: bool = True,
            path: Path = records.STORE_PATH, **answer_kwargs) -> Response:
    """Answer one question and decide whether a person needs to follow up."""
    start = time.perf_counter()
    answer = answer_question(question, role=role, history=history, use_llm=use_llm, **answer_kwargs)

    check, checked = None, False
    if answer.status == ANSWERED and verify:
        checked = True
        check = verify_answer(answer)

    confidence, reason = decide_confidence(answer, check, checked)
    # The keyword patterns win; the model's label catches wording they miss.
    topic = detect_topic(question) or topic_from_model(answer.model_topic)

    response = Response(answer, confidence, topic, check)

    if confidence == LOW or topic:
        response.handoff = records.create_handoff(
            question,
            route_to=topic.route_to if topic else STORE_MANAGER,
            reason=topic.key if topic else reason,
            detail="; ".join(check.problems) if check and not check.supported else "",
            bot_answer=answer.text if response.show_answer else "",
            sections=[h.citation for h in answer.searched],
            store=store, role=role, session_id=session_id, path=path,
        )

    response.elapsed = time.perf_counter() - start
    response.question_id = records.log_question(
        question, status=answer.status, confidence=confidence,
        topic=topic.key if topic else None, reason=reason,
        cited=[h.citation for h in answer.sources] if response.show_answer else [],
        handoff_id=response.handoff.id if response.handoff else None,
        source=answer.source, elapsed_ms=round(response.elapsed * 1000),
        store=store, role=role, session_id=session_id, path=path,
    )
    return response


def ask_a_person(response: Response, *, store: str | None = None, role: str = "associate",
                 session_id: str | None = None, path: Path = records.STORE_PATH) -> records.Handoff:
    """The associate pressed "Ask a manager" under an answer they weren't sure about."""
    a = response.answer
    handoff = records.create_handoff(
        a.question, route_to=STORE_MANAGER, reason="associate_asked",
        bot_answer=a.text if response.show_answer else "",
        sections=[h.citation for h in a.searched],
        store=store, role=role, session_id=session_id, path=path,
    )
    if response.question_id:
        records.link_question_to_handoff(response.question_id, handoff.id, path)
    response.handoff = handoff
    return handoff
