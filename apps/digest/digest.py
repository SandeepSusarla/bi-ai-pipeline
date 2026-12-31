"""Daily insight digest: compares a shop day with the 7 days before it and posts what changed.

    python -m apps.digest.digest --date 2018-01-19 [--dry-run]

The numbers and the flags come from SQL and Python. Claude only puts them into words, and its text
passes the same number check as the app. It reads the marts as REPORTER and changes nothing.
"""

import argparse
import datetime as dt
import statistics
import sys
from dataclasses import dataclass

from pydantic import BaseModel, Field

from agents.triage.triage import _escape, post_to_slack
from apps.ask_data.checks import number_problems, private_problems
from apps.ask_data.grounding import schema
from apps.ask_data.guard import guard
from apps.ask_data.llm import Claude, LLMError
from apps.ask_data.settings import MIN_ORDERS, WRITER_MODEL
from apps.ask_data.warehouse import Result, Warehouse

DAYS_BEFORE = 7
# Unusual = at least 25% from the average AND outside 2 standard deviations of the 7 days.
# The first stops a tiny move on a flat week, the second a normal weekend dip.
MIN_CHANGE, MIN_DEVIATIONS = 0.25, 2.0
VALID = "ORDER_STATUS NOT IN ('canceled', 'unavailable')"

# One row per day. Sales by purchase date, as in docs/metrics.md. Deliveries by the day they
# arrived, because almost nothing bought today is delivered today.
SALES_SQL = """
WITH ITEMS AS (
    SELECT PURCHASE_DATE, SUM(PRICE_USD) AS REVENUE_USD
    FROM ANALYTICS.MARTS.FCT_ORDER_ITEMS
    WHERE {valid} AND PURCHASE_DATE BETWEEN '{first}' AND '{day}'
    GROUP BY PURCHASE_DATE
),
ORDERS AS (
    SELECT PURCHASE_DATE, COUNT(*) AS ORDERS
    FROM ANALYTICS.MARTS.FCT_ORDERS
    WHERE {valid} AND PURCHASE_DATE BETWEEN '{first}' AND '{day}'
    GROUP BY PURCHASE_DATE
)
SELECT
    ORDERS.PURCHASE_DATE AS DAY,
    ORDERS.ORDERS AS ORDERS,
    ITEMS.REVENUE_USD AS REVENUE_USD,
    ITEMS.REVENUE_USD / ORDERS.ORDERS AS AVERAGE_ORDER_VALUE_USD
FROM ORDERS INNER JOIN ITEMS ON ORDERS.PURCHASE_DATE = ITEMS.PURCHASE_DATE
ORDER BY DAY
"""
DELIVERY_SQL = """
SELECT
    CAST(DELIVERED_TO_CUSTOMER_AT AS DATE) AS DAY,
    COUNT(*) AS DELIVERIES,
    COUNT_IF(NOT IS_DELIVERED_LATE) / COUNT(*) AS ON_TIME_RATE,
    AVG(DAYS_TO_DELIVER) AS AVERAGE_DELIVERY_DAYS
FROM ANALYTICS.MARTS.FCT_ORDERS
WHERE ORDER_STATUS = 'delivered' AND DELIVERED_TO_CUSTOMER_AT >= '{first}'
    AND DELIVERED_TO_CUSTOMER_AT < '{next}'
GROUP BY 1
ORDER BY DAY
"""
NAMES = {
    "ORDERS": "Orders",
    "REVENUE_USD": "Revenue (USD)",
    "AVERAGE_ORDER_VALUE_USD": "Average order value (USD)",
    "DELIVERIES": "Deliveries that arrived",
    "ON_TIME_RATE": "On-time rate of these deliveries (%)",
    "AVERAGE_DELIVERY_DAYS": "Average delivery days",
}


@dataclass(frozen=True)
class Move:
    metric: str
    today: float
    average: float
    change_pct: float
    unusual: bool


class Note(BaseModel):
    text: str = Field(description="Two to four plain sentences")


SYSTEM = f"""You write the daily "what changed" note of an online marketplace for its managers.
You get a table that compares one day with the average of the {DAYS_BEFORE} days before it. Code \
has already decided which moves are unusual.
- Two to four short sentences. Start with the unusual moves; if there are none, say that the day \
was within its normal range.
- Use only the numbers in the table, as they are or rounded. Don't calculate new ones.
- Don't guess causes and don't give advice. The table shows what changed, not why.
- Sales count orders by purchase date. Deliveries count by the day they arrived."""


def queries(day: dt.date) -> list[str]:
    values = {
        "valid": VALID,
        "day": day,
        "first": day - dt.timedelta(days=DAYS_BEFORE),
        "next": day + dt.timedelta(days=1),
    }
    return [SALES_SQL.format(**values), DELIVERY_SQL.format(**values)]


def compare(result: Result, day: dt.date) -> list[Move]:
    """Today against the days before, for every number column. Empty if either is missing."""
    today = [row for row in result.rows if str(row[0])[:10] == day.isoformat()]
    before = [row for row in result.rows if str(row[0])[:10] < day.isoformat()]
    if not today or len(before) < 3:
        return []
    moves = []
    for index, column in enumerate(result.columns[1:], start=1):
        scale = 100 if column == "ON_TIME_RATE" else 1
        past = [row[index] * scale for row in before]
        value, average = today[0][index] * scale, statistics.fmean(past)
        change = (value - average) / average if average else 0.0
        spread = statistics.stdev(past)
        unusual = abs(change) >= MIN_CHANGE and abs(value - average) >= MIN_DEVIATIONS * spread
        moves.append(
            Move(NAMES[column], round(value, 2), round(average, 2), round(change * 100, 1), unusual)
        )
    return moves


def as_result(moves: list[Move]) -> Result:
    return Result(
        ["METRIC", "TODAY", "AVERAGE_OF_7_DAYS_BEFORE", "CHANGE_PERCENT", "UNUSUAL"],
        [[m.metric, m.today, m.average, m.change_pct, m.unusual] for m in moves],
    )


def write_note(claude: Claude, day: dt.date, moves: list[Move]) -> str | None:
    """Claude's words, or None when they contain a number that the table doesn't have."""
    table = as_result(moves)
    message = f"Day: {day}\n" + "\n".join(str(dict(zip(table.columns, r))) for r in table.rows)  # noqa: B905
    context = f"{day} {DAYS_BEFORE} days"
    problems: list[str] = []
    for _ in range(2):
        extra = "\n\nYour last version was wrong: " + " ".join(problems) if problems else ""
        text = claude.ask("digest", WRITER_MODEL, [SYSTEM], message + extra, Note).text
        problems = number_problems(text, [table], context) + private_problems(text)
        if not problems:
            return text
    return None


def message(day: dt.date, moves: list[Move], note: str | None) -> str:
    lines = [f":bar_chart: *Shop day {day}: what changed*"]
    if not moves:
        return (
            f"{lines[0]}\nNot enough data: fewer than {MIN_ORDERS} orders that day, or no days "
            "before it to compare with."
        )
    lines.append(_escape(note) if note else "_The written note did not pass the number check._")
    for move in moves:
        mark = " :warning: unusual" if move.unusual else ""
        lines.append(
            f"• {move.metric}: *{move.today:,}* (7-day average {move.average:,}, "
            f"{move.change_pct:+}%){mark}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None, warehouse=None, claude=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", type=dt.date.fromisoformat, required=True, help="the shop day")
    parser.add_argument("--dry-run", action="store_true", help="print the note, don't post it")
    args = parser.parse_args(argv)
    warehouse, claude = warehouse or Warehouse("daily_digest"), claude or Claude()
    moves = []
    for sql in queries(args.date):
        moves += compare(warehouse.run(guard(sql, schema())), args.date)
    note = None
    if moves:
        try:
            note = write_note(claude, args.date, moves)
        except LLMError as error:
            print(f"No written note: {error}")
    text = message(args.date, moves, note)
    print(text)
    print(f"Claude cost: ${claude.usage.cost_usd:.5f}")
    if not args.dry_run:
        post_to_slack(text)
        print("Posted to Slack")
    return 0


if __name__ == "__main__":
    sys.exit(main())
