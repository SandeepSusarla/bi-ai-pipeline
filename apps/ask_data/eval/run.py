"""Ask the app the evaluation questions and compare with hand-written SQL: make ask-eval.

Costs money (Claude) and a little warehouse time, so it stops at --limit-usd.
Every run is saved in apps/ask_data/.state/, and a wrong answer lists what was expected.
"""

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import yaml

from apps.ask_data.llm import BudgetExceeded, Claude, Usage
from apps.ask_data.pipeline import AskData, Outcome
from apps.ask_data.settings import REVIEWER_MODEL, STATE_DIR, WRITER_MODEL
from apps.ask_data.warehouse import Result, Warehouse

QUESTIONS = Path(__file__).with_name("questions.yml")
MARTS = {
    "orders": "FCT_ORDERS",
    "items": "FCT_ORDER_ITEMS",
    "payments": "FCT_PAYMENTS",
    "customers": "DIM_CUSTOMERS",
    "products": "DIM_PRODUCTS",
    "sellers": "DIM_SELLERS",
    "dates": "DIM_DATE",
}
STATUSES = {"clarify": {"clarify"}, "decline": {"declined", "blocked"}}


def expected_sql(case: dict) -> str:
    return case["sql"].format(**{k: f"ANALYTICS.MARTS.{v}" for k, v in MARTS.items()})


def same(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        # The app may round, or show a rate as a percentage.
        return any(abs(a - x) <= max(0.006 * scale, abs(a) * 1e-4) for x, scale in _readings(b))
    return str(a)[:10].lower() == str(b)[:10].lower()


def _readings(number: float) -> list[tuple[float, float]]:
    return [(number, 0.1 if abs(number) <= 1 else 1), (number / 100, 0.01)]


def is_correct(case: dict, outcome: Outcome, expected: Result | None) -> bool:
    if case["expect"] != "answer":
        return outcome.status in STATUSES[case["expect"]]
    if outcome.status != "answered" or outcome.result is None:
        return False
    wanted = [cell for row in expected.rows for cell in row if not isinstance(cell, bool)]
    if case["compare"] == "value":
        wanted = [cell for cell in wanted if isinstance(cell, (int, float))]
    found = [cell for row in outcome.result.rows for cell in row]
    return all(any(same(cell, other) for other in found) for cell in wanted)


def run_expected(warehouse: Warehouse, sql: str) -> Result:
    """Our own SQL, so it skips the guard. Same user, same role."""
    warehouse.data_window()  # opens the connection
    cursor = warehouse._connection.cursor()
    cursor.execute(sql)
    from apps.ask_data.warehouse import _plain

    return Result(
        [c[0] for c in cursor.description], [[_plain(v) for v in row] for row in cursor.fetchall()]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit-usd", type=float, default=1.0)
    parser.add_argument("--only", nargs="*", help="question ids, such as q07 q19")
    parser.add_argument("--sql-only", action="store_true", help="run only our SQL (no Claude)")
    args = parser.parse_args()

    cases = yaml.safe_load(QUESTIONS.read_text())
    if args.only:
        cases = [case for case in cases if case["id"] in args.only]
    usage = Usage(limit_usd=args.limit_usd)
    warehouse = Warehouse("ask_data_eval")
    app = AskData(warehouse=warehouse, claude=Claude(usage))
    report, start = [], time.time()
    for case in cases:
        expected = run_expected(warehouse, expected_sql(case)) if "sql" in case else None
        if args.sql_only:
            print(case["id"], case["question"], expected.rows if expected else case["expect"])
            continue
        began = time.time()
        outcome = app.ask(case["question"])
        if usage.cost_usd >= args.limit_usd:
            raise BudgetExceeded(f"Stopped at ${usage.cost_usd:.2f}.")
        ok = is_correct(case, outcome, expected)
        print(
            f"{'PASS' if ok else 'FAIL'} {case['id']} {outcome.status:9} "
            f"${outcome.cost_usd:.4f} {time.time() - began:4.0f}s  {case['question']}"
        )
        entry = {**case, "ok": ok, "outcome": outcome.to_dict()}
        if not ok:
            entry["expected"] = expected.rows if expected else case["expect"]
            print(f"     got: {outcome.text}\n     expected: {str(entry['expected'])[:300]}")
        report.append(entry)
    warehouse.close()
    if args.sql_only:
        return 0

    passed = sum(entry["ok"] for entry in report)
    summary = {
        "writer": WRITER_MODEL,
        "reviewer": REVIEWER_MODEL,
        "correct": passed,
        "questions": len(report),
        "cost_usd": round(usage.cost_usd, 4),
        "seconds": round(time.time() - start),
        "calls": len(usage.calls),
        "input_tokens": sum(c["input_tokens"] for c in usage.calls),
        "cache_read_tokens": sum(c["cache_read_tokens"] for c in usage.calls),
        "output_tokens": sum(c["output_tokens"] for c in usage.calls),
    }
    print(json.dumps(summary, indent=2))
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S")
    path = STATE_DIR / f"eval_{stamp}.json"
    path.write_text(json.dumps({"summary": summary, "cases": report}, indent=2, default=str))
    print(f"Details: {path}")
    return 0 if passed == len(report) else 1


if __name__ == "__main__":
    sys.exit(main())
