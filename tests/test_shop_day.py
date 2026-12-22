"""Which day an Airflow run replays: tested against Postgres (schema shop_test)."""

from datetime import date

import pytest

from ingestion import shop_db
from ingestion.shop_day import DayInProgress, claim_day, complete_day

JAN_10, JAN_11, JAN_12 = date(2018, 1, 10), date(2018, 1, 11), date(2018, 1, 12)


@pytest.fixture
def shop(conn):
    """A shop replayed up to 2018-01-10."""
    shop_db.create_tables(conn)
    shop_db.log_day(conn, JAN_10, 0, 0, 0, 0)
    conn.commit()
    return conn


def test_a_run_claims_the_day_after_the_last_replayed_one(shop):
    assert claim_day(shop, "run_1") == JAN_11


def test_the_same_run_keeps_its_day_even_after_replaying_it(shop):
    claim_day(shop, "run_1")
    shop_db.log_day(shop, JAN_11, 0, 0, 0, 0)
    assert claim_day(shop, "run_1") == JAN_11


def test_a_second_run_waits_until_the_day_is_completed(shop):
    claim_day(shop, "run_1")
    shop_db.log_day(shop, JAN_11, 0, 0, 0, 0)
    with pytest.raises(DayInProgress, match="2018-01-11"):
        claim_day(shop, "run_2")
    assert complete_day(shop, JAN_11)
    assert claim_day(shop, "run_2") == JAN_12


def test_completing_twice_is_harmless(shop):
    claim_day(shop, "run_1")
    assert complete_day(shop, JAN_11)
    assert complete_day(shop, JAN_11)


def test_completing_a_day_replayed_by_hand(shop):
    assert complete_day(shop, JAN_10) is False


def test_an_empty_shop_is_an_error(conn):
    shop_db.create_tables(conn)
    with pytest.raises(RuntimeError, match="make load-pg"):
        claim_day(conn, "run_1")
