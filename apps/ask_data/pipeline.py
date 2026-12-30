"""The path of one question, in plain Python: code decides what happens next, the agents don't.

plan -> guard (code) -> review SQL -> run -> draft -> check numbers (code) -> review answer -> show
"""

import re
import time
from dataclasses import asdict, dataclass, field

from apps.ask_data import checks
from apps.ask_data.agents import Reviewer, Writer
from apps.ask_data.grounding import metrics_text, schema
from apps.ask_data.guard import GuardedQuery, Refused, guard
from apps.ask_data.llm import Claude, LLMError, Usage, log
from apps.ask_data.settings import MAX_ROUNDS, MAX_ROWS, MIN_ORDERS
from apps.ask_data.warehouse import Result, Warehouse

BLOCKED = "I can't show an answer to this question: "
DECLINED = "The data here can't answer that question."
NO_ROWS = (
    f"No result to show: either nothing matches, or fewer than {MIN_ORDERS} orders do, and groups "
    "that small are never shown."
)


@dataclass
class Outcome:
    question: str
    status: str  # answered, clarify, declined, no_rows, blocked or error
    text: str
    sql: str = ""
    result: Result | None = None
    chart: str = "none"
    caveats: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    verdicts: list[dict] = field(default_factory=list)
    cost_usd: float = 0.0
    from_cache: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class AskData:
    """Answers questions. Give it other parts (fakes) to test it without Claude or Snowflake."""

    def __init__(self, warehouse=None, claude=None, writer=None, reviewer=None, usage=None):
        self.claude = claude or Claude(usage or Usage())
        self.warehouse = warehouse or Warehouse()
        self.writer = writer or Writer(self.claude)
        self.reviewer = reviewer or Reviewer(self.claude)
        self._window: Result | None = None
        self._window_read_at = 0.0

    @property
    def window(self) -> Result:
        """Which days the data covers. Read again after 10 minutes: the marts may be rebuilt."""
        if self._window is None or time.monotonic() - self._window_read_at > 600:
            self._window, self._window_read_at = self.warehouse.data_window(), time.monotonic()
        return self._window

    def ask(self, question: str, history: list[dict] | None = None) -> Outcome:
        outcome = Outcome(question.strip(), "error", "")
        spent = self.claude.usage.cost_usd
        try:
            self._answer(outcome, history or [])
        except LLMError as error:
            outcome.status, outcome.text, outcome.result = "error", str(error), None
        outcome.cost_usd = self.claude.usage.cost_usd - spent
        log("answers", {k: v for k, v in outcome.to_dict().items() if k != "result"})
        return outcome

    def _answer(self, outcome: Outcome, history: list[dict]) -> None:
        query = self._approved_query(outcome, history)
        if query is None:
            return
        result = outcome.result
        if problems := checks.result_problems(result):
            self._block(outcome, problems)
        elif not result.rows or all(cell is None for row in result.rows for cell in row):
            outcome.status, outcome.text = "no_rows", NO_ROWS
        elif text := self._approved_text(outcome, history, query, result):
            outcome.status, outcome.text = "answered", text
            outcome.caveats = caveats(query, result)

    def _approved_query(self, outcome: Outcome, history: list[dict]) -> GuardedQuery | None:
        """Plan, guard, review and run. Sets outcome and returns None when it ends here."""
        question, previous, reasons = outcome.question, "", []
        for round_number in range(MAX_ROUNDS + 1):
            plan = self.writer.plan(question, history, self.window, previous, reasons)
            if plan.decision != "answer":
                self._no_query(outcome, plan)
                return None
            previous = plan.sql
            query, verdict, reasons = self._judge_sql(question, history, plan.sql)
            self._record(outcome, "sql", round_number, verdict, reasons)
            if verdict == "block":
                self._block(outcome, reasons)
                return None
            if verdict == "approve":
                try:
                    outcome.result = self.warehouse.run(query)
                except Exception as error:  # Snowflake's message helps the writer fix the SQL
                    if not _is_sql_error(error):
                        raise
                    reasons = [f"Snowflake refused it: {str(error).splitlines()[-1][:300]}"]
                    self._record(outcome, "snowflake", round_number, "revise", reasons)
                    continue
                outcome.sql, outcome.tables = query.sql, list(query.tables)
                outcome.metrics = [m for m in plan.metrics if f"#### {m}\n" in metrics_text()]
                outcome.chart = plan.chart
                return query
        self._block(outcome, reasons)
        return None

    def _judge_sql(self, question, history, sql):
        try:
            query = guard(sql, schema())
        except Refused as refusal:
            return None, "revise", [str(refusal)]
        review = self.reviewer.review_sql(question, history, self.window, query.sql)
        return query, review.verdict, review.reasons

    def _approved_text(self, outcome, history, query, result) -> str | None:
        question, previous, reasons = outcome.question, "", []
        for round_number in range(MAX_ROUNDS + 1):
            text = self.writer.draft(
                question, history, self.window, query.sql, result, previous, reasons
            ).answer
            verdict, reasons = self.judge_text(question, history, query.sql, result, text)
            self._record(outcome, "answer", round_number, verdict, reasons)
            if verdict == "approve":
                return text
            if verdict == "block":
                break
            previous = text
        # The reasons may repeat a wrong number, so they go to the log and not to the user.
        self._block(outcome, ["the draft did not pass the check of its numbers and claims."])
        return None

    def judge_text(self, question, history, sql, result, text) -> tuple[str, list[str]]:
        """Code first: it is free and can't be persuaded. Then the reviewer agent."""
        problems = checks.private_problems(text)
        problems += checks.number_problems(text, [result, self.window], question)
        if problems:
            return "revise", problems
        review = self.reviewer.review_answer(question, history, self.window, sql, result, text)
        return review.verdict, review.reasons

    def _no_query(self, outcome: Outcome, plan) -> None:
        """A clarifying question or a refusal. No query ran, so it may not contain a new number."""
        outcome.status = "clarify" if plan.decision == "clarify" else "declined"
        problems = checks.private_problems(plan.message)
        problems += checks.number_problems(plan.message, [self.window], outcome.question)
        self._record(outcome, "message", 0, "revise" if problems else "approve", problems)
        if plan.message and not problems:
            outcome.text = plan.message
        elif outcome.status == "clarify":
            outcome.text = "Can you say more exactly what you want to know, and for which period?"
        else:
            outcome.text = DECLINED

    @staticmethod
    def _block(outcome: Outcome, reasons: list[str]) -> None:
        outcome.status, outcome.result = "blocked", None
        outcome.text = BLOCKED + (" ".join(reasons) or "the reviewer did not approve it.")

    @staticmethod
    def _record(outcome: Outcome, stage: str, round_number: int, verdict: str, reasons) -> None:
        entry = {"stage": stage, "round": round_number, "verdict": verdict, "reasons": reasons}
        outcome.verdicts.append(entry)
        log("verdicts", {"question": outcome.question, **entry})


def _is_sql_error(error: Exception) -> bool:
    return type(error).__name__ == "ProgrammingError"


def caveats(query: GuardedQuery, result: Result) -> list[str]:
    """Fixed sentences chosen by code from what the SQL uses, so none is forgotten or invented."""
    sql, found = query.sql.upper(), []
    if re.search(r"DAYS_TO_DELIVER|IS_DELIVERED_LATE|DELIVERED_TO_CUSTOMER_AT", sql):
        found.append(
            "Delivery figures cover delivered orders only. The newest months look better than they "
            "are, because their slow orders have not arrived yet."
        )
    if "_USD" in sql or "BRL_TO_USD_RATE" in sql:
        found.append(
            "US dollars use the exchange rate of the purchase day. On weekends and holidays, the "
            "last earlier rate is carried forward."
        )
    if "CUSTOMER_SK" in sql and "DIM_CUSTOMERS" in sql:
        found.append("Customer places are the address at the time of the order.")
    if "REVIEW_SCORE" in sql:
        found.append("Reviews: the latest review per order; orders without one don't count.")
    if query.is_grouped:
        found.append(f"Groups with fewer than {MIN_ORDERS} orders are left out.")
    if len(result.rows) >= MAX_ROWS:
        found.append(f"Only the first {MAX_ROWS} rows are shown.")
    return found
