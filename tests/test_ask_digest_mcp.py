"""The daily digest and the MCP server, with Claude and Snowflake faked."""

import asyncio
import datetime as dt

import pytest

from apps.ask_data import grounding, llm
from apps.ask_data.agents import Verdict
from apps.ask_data.guard import guard
from apps.ask_data.pipeline import AskData
from apps.ask_data.warehouse import Result
from apps.digest import digest
from mcp_server import server
from tests.ask_fakes import APPROVE, ORDERS_SQL, FakeClaude, FakeWarehouse, draft, plan

DAY = dt.date(2018, 1, 18)


@pytest.fixture(autouse=True)
def offline(monkeypatch, manifest_path, tmp_path):
    monkeypatch.setattr(grounding, "MANIFEST", manifest_path)
    monkeypatch.setattr(llm, "STATE_DIR", tmp_path)
    for cached in (grounding.marts, grounding.tables_text, grounding.grounding):
        cached.cache_clear()


# --- Digest ---


def week(today, before=(100, 104, 96, 101, 99, 102, 98)):
    days = [DAY - dt.timedelta(days=7 - i) for i in range(7)] + [DAY]
    rows = [[d.isoformat(), n] for d, n in zip(days, [*before, today], strict=True)]
    return Result(["DAY", "ORDERS"], rows)


def test_a_move_is_unusual_only_when_big_and_outside_the_normal_spread():
    [drop] = digest.compare(week(60), DAY)
    assert (drop.today, drop.average, drop.change_pct, drop.unusual) == (60, 100, -40.0, True)
    [small] = digest.compare(week(110), DAY)  # far outside the spread, but only 10%
    assert not small.unusual
    [noisy] = digest.compare(week(60, (40, 160, 50, 150, 100, 60, 140)), DAY)  # a wild week
    assert not noisy.unusual


def test_no_comparison_without_the_day_or_enough_days_before():
    assert digest.compare(Result(["DAY", "ORDERS"], week(60).rows[:-1]), DAY) == []
    assert digest.compare(Result(["DAY", "ORDERS"], week(60).rows[-3:]), DAY) == []


def test_the_digest_queries_pass_the_guard():
    for sql in digest.queries(DAY):
        query = guard(sql, grounding.schema())
        assert ">= 10" in query.sql
        assert set(query.tables) <= {"FCT_ORDERS", "FCT_ORDER_ITEMS"}


def note_claude(*texts):
    claude = FakeClaude()
    claude.answers[digest.Note] = [digest.Note(text=text) for text in texts]
    return claude


def test_a_note_with_an_invented_number_is_rewritten_or_left_out():
    moves = digest.compare(week(60), DAY)
    good = "Orders fell to 60, 40% below the average of 100."
    assert digest.write_note(note_claude("Orders fell by 55%.", good), DAY, moves) == good
    assert digest.write_note(note_claude("Orders fell by 55%."), DAY, moves) is None
    text = digest.message(DAY, moves, None)
    assert "Orders: *60* (7-day average 100.0, -40.0%) :warning: unusual" in text


def test_a_dry_run_posts_nothing(monkeypatch, capsys):
    monkeypatch.setattr(digest, "post_to_slack", lambda _: pytest.fail("posted"))
    claude = note_claude("Orders fell to 60.")
    digest.main(["--date", "2018-01-18", "--dry-run"], FakeWarehouse(week(60)), claude)
    assert "Orders fell to 60." in capsys.readouterr().out


# --- MCP server ---


@pytest.fixture
def warehouse(monkeypatch):
    fake = FakeWarehouse()
    claude = FakeClaude([plan()], [draft()], [APPROVE])
    monkeypatch.setattr(server, "_app", AskData(warehouse=fake, claude=claude))
    return fake


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM ANALYTICS.MARTS.FCT_ORDERS",
        "DROP TABLE ANALYTICS.MARTS.FCT_ORDERS",
        f"{ORDERS_SQL}; DROP TABLE ANALYTICS.MARTS.FCT_ORDERS",
        "SELECT COUNT(*) AS N FROM RAW.SHOP.ORDERS",
        "SELECT COUNT(*) AS N FROM SHARE.PARTNER.FCT_PARTNER_DELIVERIES",
        "SELECT CUSTOMER_UNIQUE_ID FROM ANALYTICS.MARTS.FCT_ORDERS",
    ],
)
def test_the_mcp_tool_refuses_unsafe_sql(warehouse, sql):
    assert server.query_marts("How many orders?", sql).startswith("Refused: ")
    assert warehouse.queries == []


def test_the_mcp_tool_runs_reviewed_sql(warehouse):
    answer = server.query_marts("How many orders?", ORDERS_SQL)
    assert "1234" in answer and "LIMIT 200" in answer
    assert server._app.claude.messages[0][0] == "review_sql"


def test_the_mcp_tool_obeys_the_reviewer(warehouse):
    verdict = Verdict(verdict="revise", reasons=["It counts canceled orders."])
    server._app.claude.answers[Verdict] = [verdict]
    answer = server.query_marts("Valid orders?", ORDERS_SQL)
    assert answer == "Refused: It counts canceled orders."
    assert warehouse.queries == []


def test_ask_marts_returns_the_reviewed_answer(warehouse):
    assert server.ask_marts("How many orders?").startswith("There are 1,234 orders.")


def test_the_server_offers_exactly_these_tools():
    tools = asyncio.run(server.mcp.list_tools())
    assert {tool.name for tool in tools} == {"ask_marts", "query_marts", "describe_marts"}
