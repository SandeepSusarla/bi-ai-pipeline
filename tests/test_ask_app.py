"""The app's extras: cache, feedback, follow-ups, the executive report and the page itself."""

import json

import pytest
import yaml
from streamlit.testing.v1 import AppTest

from apps.ask_data import grounding, llm
from apps.ask_data.pipeline import AskData
from apps.ask_data.report import (
    ReportBuilder,
    ReportDraft,
    ReportPlan,
    is_report_request,
    to_markdown,
    to_pdf,
)
from apps.ask_data.store import AnswerCache, cache_key, save_feedback
from apps.ask_data.warehouse import Result
from tests.ask_fakes import APPROVE, WINDOW, FakeClaude, FakeWarehouse, draft, plan


@pytest.fixture(autouse=True)
def offline(monkeypatch, manifest_path, tmp_path):
    monkeypatch.setattr(grounding, "MANIFEST", manifest_path)
    monkeypatch.setattr(llm, "STATE_DIR", tmp_path)
    for cached in (grounding.marts, grounding.tables_text, grounding.grounding):
        cached.cache_clear()


def fake_app(**kwargs):
    claude = FakeClaude([plan()], [draft()], [APPROVE])
    return AskData(warehouse=FakeWarehouse(**kwargs), claude=claude)


def test_a_repeated_question_is_free_until_the_marts_change():
    cache = AnswerCache()
    key = cache_key("How many orders?", [], WINDOW)
    cache.put(key, fake_app().ask("How many orders?"))
    again = cache.get(cache_key("  how many ORDERS ", [], WINDOW))
    assert again.text == "There are 1,234 orders."
    assert again.cost_usd == 0 and again.from_cache
    assert again.result.rows == [[1234]]

    rebuilt = Result(WINDOW.columns, [[*WINDOW.rows[0][:2], "2026-12-31T09:00:00"]])
    assert cache_key("How many orders?", [], rebuilt) != key
    follow_up = [{"question": "Revenue?", "sql": "SELECT 1"}]
    assert cache_key("How many orders?", follow_up, WINDOW) != key


def test_a_follow_up_gets_the_previous_question_and_sql():
    app = fake_app()
    app.ask("now split that by state", [{"question": "Revenue?", "sql": "SELECT X", "text": "Y"}])
    message = app.claude.messages[0][1]
    assert "Question: Revenue?" in message and "SQL: SELECT X" in message
    assert message.index("Revenue?") < message.index("now split that by state")


def test_a_thumbs_down_saves_the_question_sql_and_note(tmp_path):
    outcome = fake_app().ask("How many orders?")
    save_feedback(outcome, good=False, note="Canceled orders are in")
    vote = json.loads((tmp_path / "feedback.jsonl").read_text())
    assert (vote["good"], vote["note"]) == (False, "Canceled orders are in")
    assert vote["sql"] == outcome.sql
    case = yaml.safe_load((tmp_path / "failed_questions.yml").read_text())[0]
    assert case["question"] == "How many orders?" and case["app_sql"] == outcome.sql


# --- Executive report ---

MONTHS = Result(["MONTH", "ORDERS"], [["2017-08-01", 4000], ["2017-09-01", 4200]])
SQL = "SELECT COUNT(*) AS ORDERS FROM ANALYTICS.MARTS.FCT_ORDERS"
PART = {"heading": "Orders per month", "question": "Orders per month?", "sql": SQL, "chart": "line"}


REQUEST = "Executive summary of Q3 2017"


def report_builder(paragraph, clarify="", sql=SQL):
    claude = FakeClaude([], [], [APPROVE])
    parts = [{**PART, "heading": "Totals", "chart": "none"}, {**PART, "sql": sql}]
    claude.answers[ReportPlan] = [ReportPlan(title="Q3 2017", clarify=clarify, parts=parts)]
    headlines = [{"label": "Orders in September", "value": "4,200"}]
    claude.answers[ReportDraft] = [ReportDraft(headlines=headlines, commentary=[paragraph])]
    return ReportBuilder(AskData(warehouse=FakeWarehouse(MONTHS), claude=claude))


def test_reports_are_made_only_when_asked_for():
    assert is_report_request("Executive summary of Q3 delivery performance")
    assert is_report_request("Give me a one-page report on reviews")
    assert not is_report_request("How was delivery in Q3?")
    assert not is_report_request("Which orders were reported late?")


def test_a_report_has_numbers_chart_and_downloads():
    report = report_builder("Orders rose from 4,000 to 4,200.").build(
        "Executive summary of Q3 2017"
    )
    assert report.status == "ready"
    markdown = to_markdown(report)
    assert "**Orders in September:** 4,200" in markdown and "data:image/png;base64" in markdown
    pdf = to_pdf(report)
    assert pdf.startswith(b"%PDF") and pdf.count(b"/Type /Page\n") == 1


def test_a_report_with_an_invented_number_is_blocked():
    report = report_builder("Orders will reach 9,000 next year.").build(
        "Executive summary of Q3 2017"
    )
    assert report.status == "blocked" and "9,000" not in report.text


def test_report_sql_goes_through_the_guard():
    report = report_builder("x", sql="SELECT * FROM RAW.SHOP.ORDERS").build("Executive summary")
    assert report.status == "blocked" and not report.parts


def test_an_unclear_report_request_asks_back():
    report = report_builder("x", clarify="Which quarter do you mean?").build("Executive summary")
    assert (report.status, report.text) == ("clarify", "Which quarter do you mean?")


# --- The page ---


def test_the_page_answers_shows_the_cost_and_uses_the_cache(monkeypatch):
    from apps.ask_data import pipeline

    app = fake_app()
    monkeypatch.setattr(pipeline, "AskData", lambda: app)
    page = AppTest.from_file("../apps/ask_data/app.py", default_timeout=30).run()
    assert not page.exception
    page.chat_input[0].set_value("How many orders?").run()
    assert not page.exception
    assert "There are 1,234 orders." in [m.value for m in page.markdown]
    assert page.metric[0].value == "$0.0040"
    assert "FCT_ORDERS" in page.code[0].value

    page.button[0].click().run()  # new conversation, same question
    page.chat_input[0].set_value("how many orders").run()
    assert not page.exception
    assert page.metric[0].value == "$0.0000"


def test_the_page_says_what_is_missing_instead_of_crashing(monkeypatch):
    from apps.ask_data import pipeline

    class NotConfigured(FakeWarehouse):
        def data_window(self):
            raise RuntimeError("ASK_SNOWFLAKE_USER is not set. Add it to .env")

    app = AskData(warehouse=NotConfigured(), claude=FakeClaude([plan()], [draft()], [APPROVE]))
    monkeypatch.setattr(pipeline, "AskData", lambda: app)
    page = AppTest.from_file("../apps/ask_data/app.py", default_timeout=30).run()
    page.chat_input[0].set_value("How many orders?").run()
    assert not page.exception
    assert "ASK_SNOWFLAKE_USER is not set" in page.error[0].value
