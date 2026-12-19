"""Tests for the rates load: a fake API client, with DuckDB in place of Snowflake."""

from datetime import date, timedelta
from decimal import Decimal

from ingestion.frankfurter import Rate
from ingestion.load_fx import FIRST_DAY, daily_rates
from ingestion.run_log import run_pipeline
from tests.fakes import FakeSnowflake


class FakeClient:
    """One rate per weekday, like the ECB, and a record of the ranges asked for."""

    def __init__(self):
        self.ranges = []

    def get_rates(self, start, end):
        self.ranges.append((start, end))
        days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        return [Rate(day, "BRL", "USD", 0.30541) for day in days if day.weekday() < 5]


def load(warehouse, client, end):
    source = daily_rates(client, end)
    return run_pipeline(FakeSnowflake(), warehouse.pipeline("fx"), source, ["daily_rates"])


def test_later_runs_ask_only_for_new_dates(warehouse):
    client = FakeClient()
    # Friday 2 September to Friday 9 September 2016.
    assert load(warehouse, client, date(2016, 9, 9)) == {"daily_rates": 6}
    assert load(warehouse, client, date(2016, 9, 13)) == {"daily_rates": 2}
    assert client.ranges == [
        (FIRST_DAY, date(2016, 9, 9)),
        (date(2016, 9, 10), date(2016, 9, 13)),
    ]
    assert warehouse.query("SELECT count(*), count(DISTINCT rate_date) FROM fx.daily_rates") == [
        (8, 8)
    ]


def test_no_api_call_when_everything_is_loaded(warehouse):
    client = FakeClient()
    load(warehouse, client, date(2016, 9, 9))
    assert load(warehouse, client, date(2016, 9, 9)) == {"daily_rates": 0}
    assert len(client.ranges) == 1


def test_rate_is_stored_as_an_exact_decimal(warehouse):
    load(warehouse, FakeClient(), FIRST_DAY)
    assert warehouse.query("SELECT rate_date, rate, typeof(rate) FROM fx.daily_rates") == [
        (FIRST_DAY, Decimal("0.30541000"), "DECIMAL(18,8)")
    ]
