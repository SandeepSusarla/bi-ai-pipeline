"""Fakes for the AI layer: no test calls Claude or Snowflake."""

from apps.ask_data.agents import Draft, Plan, Verdict
from apps.ask_data.llm import Usage
from apps.ask_data.warehouse import Result

WINDOW = Result(
    ["FIRST_PURCHASE_DATE", "LAST_PURCHASE_DATE", "MARTS_BUILT_AT_UTC"],
    [["2016-09-04", "2018-01-18", "2026-12-26T17:19:00"]],
)
ORDERS_SQL = "SELECT COUNT(*) AS ORDERS FROM ANALYTICS.MARTS.FCT_ORDERS"


class FakeWarehouse:
    def __init__(self, result=None):
        self.result = result or Result(["ORDERS"], [[1234]])
        self.queries = []

    def data_window(self):
        return WINDOW

    def run(self, query):
        self.queries.append(query.sql)
        return self.result


class FakeClaude:
    """Returns prepared answers per output type, in order. The last one repeats."""

    def __init__(self, plans=(), drafts=(), verdicts=()):
        self.usage = Usage()
        self.answers = {Plan: list(plans), Draft: list(drafts), Verdict: list(verdicts)}
        self.messages = []

    def ask(self, purpose, model, system, message, output):
        self.messages.append((purpose, message))
        self.usage.add({"purpose": purpose, "cost_usd": 0.001})
        queue = self.answers[output]
        return queue.pop(0) if len(queue) > 1 else queue[0]


def plan(sql=ORDERS_SQL, decision="answer", message="", metrics=("Orders",), chart="none"):
    return Plan(decision=decision, message=message, sql=sql, metrics=list(metrics), chart=chart)


def draft(text="There are 1,234 orders."):
    return Draft(answer=text)


APPROVE = Verdict(verdict="approve", reasons=[])


def revise(reason="Wrong."):
    return Verdict(verdict="revise", reasons=[reason])
