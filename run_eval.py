"""
Run the Store Associate Assistant against the golden questions and save the results.

    python run_eval.py                 # everything, through Azure (about 2-4 minutes)
    python run_eval.py --only numeric  # one category, or a question id
    python run_eval.py --offline       # no Azure: checks the plumbing only
    python run_eval.py --no-save       # don't overwrite evals/results/latest.json

Results go to evals/results/latest.json (shown on the Assistant insights page)
and one summary line is added to evals/results/history.jsonl.
"""

from __future__ import annotations

import argparse
import sys

from insights import llm
from policy.evaluate import (ai_judge, load_golden, run_eval, run_metadata, save_results,
                             summarize)
from policy.index import ensure_index


def pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="run one category (e.g. numeric) or one question id")
    parser.add_argument("--offline", action="store_true", help="no Azure calls")
    parser.add_argument("--no-judge", action="store_true", help="code checks only, no AI judge")
    parser.add_argument("--no-save", action="store_true", help="don't write results files")
    parser.add_argument("--workers", type=int, default=4, help="questions run at once")
    args = parser.parse_args()

    use_llm = not args.offline
    if use_llm and not llm.is_configured():
        print("Azure OpenAI isn't configured in .env. Use --offline to check the plumbing only.")
        return 1

    ensure_index()
    items = load_golden()
    if args.only:
        items = [i for i in items if args.only in (i["id"], i["category"])]
        if not items:
            print(f"No golden questions match '{args.only}'.")
            return 1

    print(f"Running {len(items)} questions ({'Azure OpenAI' if use_llm else 'offline'})...\n")

    def progress(r: dict) -> None:
        mark = "PASS" if r["passed"] else "FAIL"
        extra = "  <- confidently wrong" if r.get("confidently_wrong") else ""
        if "error" in r:
            extra = f"  error: {r['error']}"
        print(f"  {mark}  {r['id']:15} {r.get('confidence', ''):6} "
              f"{'answered' if r.get('shown') else '':8} "
              f"{('-> ' + r['route']) if r.get('route') else '':20}{extra}")

    results = run_eval(items, use_llm=use_llm, judge=None if args.no_judge else ai_judge,
                       workers=args.workers, progress=progress)
    summary = summarize(results)

    print(f"\nPassed {summary['passed']}/{summary['total']} ({pct(summary['pass_rate'])})")
    print(f"  Confidently wrong:  {summary['confidently_wrong']} "
          f"(wrong answers shown at any confidence: {summary['wrong_answers_shown']})")
    print(f"  Answer accuracy:    {pct(summary['answer_accuracy'])}")
    print(f"  Citation accuracy:  {pct(summary['citation_accuracy'])}")
    print(f"  Handoff precision:  {pct(summary['handoff_precision'])}   "
          f"recall: {pct(summary['handoff_recall'])}   route accuracy: {pct(summary['route_accuracy'])}")
    print(f"  Average time:       {summary['avg_seconds']}s per question")
    print("\nBy category:")
    for cat, c in summary["by_category"].items():
        print(f"  {cat:12} {c['passed']}/{c['total']}")

    failed = [r for r in results if not r["passed"]]
    if failed:
        print("\nFailures:")
        for r in failed:
            print(f"\n  {r['id']}: {r['question']}")
            for key in ("expected", "expected_route", "route", "confidence", "reason", "outcome_ok",
                        "route_ok", "sources_ok", "content_ok", "cited", "judge", "check_problems", "error"):
                if r.get(key) not in (None, [], ""):
                    print(f"    {key}: {r[key]}")
            if r.get("answer"):
                print(f"    answer: {r['answer']}")

    if not args.no_save and not args.only:
        path = save_results(results, summary, run_metadata(use_llm))
        print(f"\nSaved {path.relative_to(path.parents[2])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
