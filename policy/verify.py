"""
A second, separate check of every written answer before an associate sees it.

The answer step can still misread a rule (in testing it once said a $12 drawer
shortage needed a Loss Prevention report, when that rule starts at $20). This
pass gives a fresh model call only the answer and the sections it cites, and
asks one narrow question: is every statement actually supported?

An answer that fails is not shown; the question goes to a person instead.
If the check itself can't run (Azure error, unreadable reply), it returns
None and the answer is shown with a "confirm with your manager" note.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from insights import llm
from policy.answer import Answer, format_sections

VERIFY_SYSTEM_PROMPT = """You check answers written for Verdi Home and Style store associates
before they are shown. You get the associate's question, an answer, and the policy sections
the answer cites (labelled [1], [2]... to match the answer's citations).

Split the answer into its separate statements. For each one:
1. Copy the exact words from the sections that support it ("" if there are none).
2. Decide if those words really support the statement for THIS question. Apply limits
   exactly: a rule for "over $20" does not apply to $12; "within 14 days" does not cover
   20 days. A rule that applies only above a limit the question doesn't reach is NOT
   support.
General knowledge never counts as support. Leaving out detail is fine; only wrong or
unsupported statements fail.

These count as supported:
- A direct "Yes." or "No." that follows from the cited rules for this question (for
  example "No." before a quoted rule that forbids it).
- A statement that is true according to the sections, even if it isn't strictly needed,
  EXCEPT a rule whose condition the question's situation doesn't meet (e.g. "variances over
  $20 need a report" in an answer about $12). That misleads the associate: mark it unsupported.
- A plain-words restatement of a rule that keeps its meaning and limits.

Respond with JSON only:
{"statements": [{"statement": "...", "quote": "...", "supported": true or false}],
 "supported": true only if every statement is supported,
 "problems": ["short description of each unsupported statement"]}"""


@dataclass
class Check:
    supported: bool
    problems: list[str] = field(default_factory=list)


def build_messages(answer: Answer) -> list[dict]:
    user = (f"{format_sections(answer.sources, prefix='')}\n\n"
            f"Question: {answer.question}\n\nAnswer: {answer.text}")
    return [{"role": "system", "content": VERIFY_SYSTEM_PROMPT},
            {"role": "user", "content": user}]


def verify_answer(answer: Answer) -> Check | None:
    """Check a written answer against its cited sections. None = check couldn't run."""
    if not answer.sources or not answer.text:
        return None
    try:
        reply = llm._parse_json(llm._chat(build_messages(answer), want_json=True))
    except (ValueError, json.JSONDecodeError):
        return None
    except Exception:
        return None  # Azure problem: don't block the answer, just flag it as unchecked
    supported = reply.get("supported")
    statements = reply.get("statements") or []
    if not isinstance(supported, bool):
        return None
    # Belt and braces: any single unsupported statement fails the whole answer,
    # even if the model's overall verdict says otherwise.
    failed = [s for s in statements if isinstance(s, dict) and s.get("supported") is False]
    if failed:
        supported = False
    problems = [str(p) for p in reply.get("problems") or [] if str(p).strip()]
    if not supported and not problems:
        problems = [str(s.get("statement", "")) for s in failed] or ["Unsupported statement"]
    return Check(supported, problems)
