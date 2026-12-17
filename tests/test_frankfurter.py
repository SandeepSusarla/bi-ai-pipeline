"""Tests for the Frankfurter client. No network: a fake session plays back responses."""

from datetime import date

import pytest
import requests

from ingestion.frankfurter import FrankfurterClient, FrankfurterError, Rate, _year_chunks


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeSession:
    """Returns (or raises) the queued outcomes in order and records each call."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def payload(rates: dict) -> dict:
    return {"amount": 1.0, "base": "BRL", "rates": {d: {"USD": r} for d, r in rates.items()}}


OK = FakeResponse(200, payload({"2018-01-02": 0.30541, "2018-01-03": 0.30643}))


def client(session, waits=None):
    return FrankfurterClient(
        session=session, sleep=(waits.append if waits is not None else lambda s: None)
    )


def test_parses_rates_and_sends_timeout():
    session = FakeSession(OK)
    rates = client(session).get_rates(date(2018, 1, 2), date(2018, 1, 3))
    assert rates == [
        Rate(date(2018, 1, 2), "BRL", "USD", 0.30541),
        Rate(date(2018, 1, 3), "BRL", "USD", 0.30643),
    ]
    call = session.calls[0]
    assert call["url"].endswith("/2018-01-02..2018-01-03")
    assert call["params"] == {"base": "BRL", "symbols": "USD"}
    assert call["timeout"] == 10.0


def test_drops_previous_business_day_the_api_adds():
    # Range starting on a holiday: the API also returns the last business day before it.
    session = FakeSession(FakeResponse(200, payload({"2017-12-29": 0.30187, "2018-01-02": 0.3})))
    rates = client(session).get_rates(date(2018, 1, 1), date(2018, 1, 2))
    assert [r.rate_date for r in rates] == [date(2018, 1, 2)]


def test_retries_server_errors_and_timeouts_with_backoff():
    waits = []
    session = FakeSession(FakeResponse(503), requests.Timeout("slow"), FakeResponse(429), OK)
    rates = client(session, waits).get_rates(date(2018, 1, 2), date(2018, 1, 3))
    assert len(rates) == 2
    assert waits == [1.0, 2.0, 4.0]  # exponential backoff


def test_gives_up_after_max_attempts():
    session = FakeSession(*[requests.ConnectionError("down")] * 4)
    with pytest.raises(FrankfurterError, match="after 4 attempts"):
        client(session).get_rates(date(2018, 1, 2), date(2018, 1, 3))
    assert len(session.calls) == 4


def test_client_errors_are_not_retried():
    session = FakeSession(FakeResponse(404, {"message": "not found"}))
    with pytest.raises(FrankfurterError, match="404"):
        client(session).get_rates(date(2018, 1, 2), date(2018, 1, 3))
    assert len(session.calls) == 1


def test_long_ranges_are_split_by_year():
    assert _year_chunks(date(2016, 9, 1), date(2018, 2, 1)) == [
        (date(2016, 9, 1), date(2016, 12, 31)),
        (date(2017, 1, 1), date(2017, 12, 31)),
        (date(2018, 1, 1), date(2018, 2, 1)),
    ]


def test_end_before_start_is_rejected():
    with pytest.raises(ValueError):
        FrankfurterClient(session=FakeSession()).get_rates(date(2018, 1, 2), date(2018, 1, 1))
