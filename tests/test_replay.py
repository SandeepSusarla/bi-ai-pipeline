"""Tests for the replay: pure logic first, then end-to-end against Postgres (schema shop_test).

The fixture data is a tiny hand-built Olist, so the tests need neither the real CSVs
nor network access. Postgres tests are skipped when the database is not reachable.
"""

import os
from datetime import date, datetime

import pandas as pd
import pytest

from ingestion.load_postgres import initial_load, write_review_history
from ingestion.olist import (
    OlistData,
    cities_by_state,
    order_state_as_of,
    orders_changed_on,
    pick_city_moves,
)
from ingestion.replay import apply_city_moves, replay_day

TS = pd.Timestamp


def make_order(
    order_id, customer_id, status, purchase, approved=None, carrier=None, delivered=None
):
    return {
        "order_id": order_id,
        "customer_id": customer_id,
        "order_status": status,
        "order_purchase_timestamp": TS(purchase),
        "order_approved_at": TS(approved) if approved else pd.NaT,
        "order_delivered_carrier_date": TS(carrier) if carrier else pd.NaT,
        "order_delivered_customer_date": TS(delivered) if delivered else pd.NaT,
        "order_estimated_delivery_date": TS("2018-01-20"),
    }


@pytest.fixture
def olist() -> OlistData:
    """Three orders around a 2018-01-02 cutoff.

    A: placed Jan 1, approved Jan 2, shipped Jan 3, delivered Jan 5 (by person P1)
    B: placed Jan 2 by the same person P1 under a new customer_id (Olist does this)
    C: placed Jan 2, approved Jan 3, then canceled (no cancel timestamp in Olist)
    """
    orders = pd.DataFrame(
        [
            make_order("A", "c1", "delivered", "2018-01-01 10:00", "2018-01-02 09:00",
                       "2018-01-03 08:00", "2018-01-05 15:00"),
            make_order("B", "c2", "delivered", "2018-01-02 11:00", "2018-01-02 11:30",
                       "2018-01-04 10:00", "2018-01-08 12:00"),
            make_order("C", "c3", "canceled", "2018-01-02 18:00", "2018-01-03 07:00"),
        ]
    )  # fmt: skip
    customers = pd.DataFrame(
        {
            "customer_id": ["c1", "c2", "c3"],
            "customer_unique_id": ["P1", "P1", "P2"],
            "customer_zip_code_prefix": ["01310", "01310", "20040"],
            "customer_city": ["sao paulo", "sao paulo", "rio de janeiro"],
            "customer_state": ["SP", "SP", "RJ"],
        }
    )
    items = pd.DataFrame(
        {
            "order_id": ["A", "B", "B", "C"],
            "order_item_id": ["1", "1", "2", "1"],
            "product_id": ["p1", "p2", "p3", "p1"],
            "seller_id": ["s1", "s1", "s2", "s1"],
            "shipping_limit_date": [TS("2018-01-04")] * 4,
            "price": ["10.50", "20.00", "5.25", "10.50"],
            "freight_value": ["1.00", "2.00", "0.50", "1.00"],
        }
    )
    payments = pd.DataFrame(
        {
            "order_id": ["A", "B", "C"],
            "payment_sequential": ["1", "1", "1"],
            "payment_type": ["credit_card", "boleto", "voucher"],
            "payment_installments": ["1", "1", "1"],
            "payment_value": ["11.50", "27.75", "11.50"],
        }
    )
    reviews = pd.DataFrame(
        {
            "review_id": ["r1", "r2"],
            "order_id": ["A", "B"],
            "review_score": ["5", "3"],
            "review_comment_title": [None, None],
            "review_comment_message": ["ótimo,\nchegou rápido", None],
            "review_creation_date": ["2018-01-03 00:00:00", "2018-01-09 00:00:00"],
            "review_answer_timestamp": ["2018-01-04 10:00:00", "2018-01-10 10:00:00"],
        }
    )
    reviews["_creation_day"] = pd.to_datetime(reviews["review_creation_date"]).dt.date
    return OlistData(orders, customers, items, payments, reviews)


def order_a(olist):
    return olist.orders.iloc[0].to_dict()


# ---------- order_state_as_of: what the shop knew at a point in time ----------


def test_order_not_visible_before_purchase(olist):
    assert order_state_as_of(order_a(olist), datetime(2018, 1, 1, 9)) is None


def test_new_order_hides_future_events(olist):
    state = order_state_as_of(order_a(olist), datetime(2018, 1, 2))
    assert state["order_status"] == "created"
    assert state["order_approved_at"] is None
    assert state["order_delivered_customer_date"] is None
    assert state["created_at"] == state["updated_at"] == datetime(2018, 1, 1, 10)


@pytest.mark.parametrize(
    ("cutoff", "status", "updated_at"),
    [
        (datetime(2018, 1, 3), "approved", datetime(2018, 1, 2, 9)),
        (datetime(2018, 1, 4), "shipped", datetime(2018, 1, 3, 8)),
        (datetime(2018, 1, 6), "delivered", datetime(2018, 1, 5, 15)),
    ],
)
def test_status_follows_lifecycle(olist, cutoff, status, updated_at):
    state = order_state_as_of(order_a(olist), cutoff)
    assert state["order_status"] == status
    assert state["updated_at"] == updated_at


def test_canceled_applies_on_last_event(olist):
    order_c = olist.orders.iloc[2].to_dict()
    assert order_state_as_of(order_c, datetime(2018, 1, 3))["order_status"] == "created"
    assert order_state_as_of(order_c, datetime(2018, 1, 4))["order_status"] == "canceled"


def test_orders_changed_on_skips_orders_placed_that_day(olist):
    # Jan 2: A (placed Jan 1) is approved; B is placed AND approved that day -> insert, not update.
    assert list(orders_changed_on(olist.orders, date(2018, 1, 2))["order_id"]) == ["A"]
    assert sorted(orders_changed_on(olist.orders, date(2018, 1, 3))["order_id"]) == ["A", "C"]


# ---------- pick_city_moves: deterministic randomness ----------

CANDIDATES = [(f"person{i:03d}", "SP") for i in range(100)]
POOL = {"SP": [("campinas", "13010"), ("santos", "11010"), ("sao paulo", "01310")]}


def test_city_moves_are_repeatable_for_the_same_day():
    day = date(2018, 3, 1)
    assert pick_city_moves(day, CANDIDATES, POOL) == pick_city_moves(day, CANDIDATES, POOL)


def test_city_moves_stay_in_state_and_respect_max():
    for offset in range(1, 29):
        moves = pick_city_moves(date(2018, 2, offset), CANDIDATES, POOL, max_moves=3)
        assert len(moves) <= 3
        for move in moves:
            assert move.new_state == "SP"
            assert (move.new_city, move.new_zip_code_prefix) in POOL["SP"]


def test_city_moves_happen_on_some_days_but_not_all():
    counts = [len(pick_city_moves(date(2018, 2, d), CANDIDATES, POOL)) for d in range(1, 29)]
    assert 0 in counts and max(counts) > 0


def test_no_candidates_means_no_moves():
    assert pick_city_moves(date(2018, 1, 1), [], POOL) == []


def test_cities_by_state_keeps_zip_as_text(olist):
    assert cities_by_state(olist.customers)["SP"] == [("sao paulo", "01310")]


# ---------- End to end against Postgres ----------


@pytest.fixture
def conn():
    """A clean shop_test schema; skipped when Postgres is not reachable."""
    psycopg = pytest.importorskip("psycopg")
    from ingestion import config

    try:
        connection = config.connect("shop_test")
    except (psycopg.OperationalError, RuntimeError) as exc:
        if os.getenv("REQUIRE_POSTGRES") == "1":  # set in CI: a silent skip would hide failures
            raise
        pytest.skip(f"PostgreSQL not reachable: {exc}")
    connection.execute("DROP SCHEMA shop_test CASCADE")
    connection.execute("CREATE SCHEMA shop_test")
    connection.execute("SET search_path TO shop_test")
    connection.commit()
    yield connection
    connection.rollback()
    connection.execute("DROP SCHEMA shop_test CASCADE")
    connection.commit()
    connection.close()


NO_MOVES: dict = {}  # an empty city pool turns random moves off, so tests are exact


def fetch(conn, query):
    return conn.execute(query).fetchall()


def snapshot(conn):
    return {
        t: fetch(conn, f"SELECT * FROM {t} ORDER BY 1, 2")
        for t in ("customers", "orders", "order_items", "order_payments")
    }


@pytest.mark.postgres
def test_initial_load_hides_the_future(conn, olist):
    counts = initial_load(conn, olist, cutoff=date(2018, 1, 2))
    assert counts == {"customers": 1, "orders": 1, "order_items": 1, "order_payments": 1}
    assert fetch(conn, "SELECT order_id, order_status, order_approved_at FROM orders") == [
        ("A", "created", None)
    ]
    assert fetch(conn, "SELECT replay_date FROM replay_log") == [(date(2018, 1, 1),)]


@pytest.mark.postgres
def test_replay_inserts_new_orders_and_updates_old_ones(conn, olist, tmp_path):
    initial_load(conn, olist, cutoff=date(2018, 1, 2))
    summary = replay_day(conn, olist, date(2018, 1, 2), tmp_path, NO_MOVES)

    assert (summary.orders_inserted, summary.orders_updated) == (2, 1)
    assert fetch(conn, "SELECT order_id, order_status FROM orders ORDER BY 1") == [
        ("A", "approved"),
        ("B", "approved"),
        ("C", "created"),
    ]
    assert fetch(conn, "SELECT count(*) FROM order_items")[0][0] == 4
    # Money arrives as text and is stored exactly.
    assert str(fetch(conn, "SELECT price FROM order_items WHERE order_item_id = 2")[0][0]) == "5.25"


@pytest.mark.postgres
def test_replay_same_day_twice_is_idempotent(conn, olist, tmp_path):
    initial_load(conn, olist, cutoff=date(2018, 1, 2))
    replay_day(conn, olist, date(2018, 1, 2), tmp_path, NO_MOVES)
    first = snapshot(conn)
    replay_day(conn, olist, date(2018, 1, 2), tmp_path, NO_MOVES)
    assert snapshot(conn) == first


@pytest.mark.postgres
@pytest.mark.parametrize("bad_day", [date(2017, 12, 31), date(2018, 1, 4)])
def test_replay_refuses_to_skip_or_go_back(conn, olist, tmp_path, bad_day):
    initial_load(conn, olist, cutoff=date(2018, 1, 2))
    with pytest.raises(RuntimeError, match="last replayed day is 2018-01-01"):
        replay_day(conn, olist, bad_day, tmp_path, NO_MOVES)


@pytest.mark.postgres
def test_replay_without_initial_load_fails_clearly(conn, olist, tmp_path):
    from ingestion import shop_db

    shop_db.create_tables(conn)
    with pytest.raises(RuntimeError, match="make load-pg"):
        replay_day(conn, olist, date(2018, 1, 2), tmp_path, NO_MOVES)


@pytest.mark.postgres
def test_replay_over_several_days_reaches_final_status(conn, olist, tmp_path):
    initial_load(conn, olist, cutoff=date(2018, 1, 2))
    for day in range(2, 9):
        replay_day(conn, olist, date(2018, 1, day), tmp_path, NO_MOVES)
    assert fetch(conn, "SELECT order_id, order_status FROM orders ORDER BY 1") == [
        ("A", "delivered"),
        ("B", "delivered"),
        ("C", "canceled"),
    ]
    assert fetch(conn, "SELECT max(replay_date) FROM replay_log")[0][0] == date(2018, 1, 8)


@pytest.mark.postgres
def test_reviews_land_in_a_dated_csv(conn, olist, tmp_path):
    initial_load(conn, olist, cutoff=date(2018, 1, 2))
    replay_day(conn, olist, date(2018, 1, 2), tmp_path, NO_MOVES)
    summary = replay_day(conn, olist, date(2018, 1, 3), tmp_path, NO_MOVES)

    assert summary.reviews_written == 1
    landed = pd.read_csv(tmp_path / "reviews" / "2018-01-03.csv", dtype=str)
    assert list(landed["review_id"]) == ["r1"]
    assert landed.loc[0, "review_comment_message"] == "ótimo,\nchegou rápido"  # newline survives
    assert "_creation_day" not in landed.columns
    # A day without reviews still gets a file (header only), so "no reviews" != "not run".
    empty = pd.read_csv(tmp_path / "reviews" / "2018-01-02.csv")
    assert empty.empty and "review_id" in empty.columns


@pytest.mark.postgres
def test_city_move_updates_every_row_of_the_person(conn, olist, tmp_path):
    initial_load(conn, olist, cutoff=date(2018, 1, 2))
    # P1 moves before placing order B under a new customer_id ...
    from ingestion.olist import CityMove

    apply_city_moves(conn, [CityMove("P1", "campinas", "13010", "SP")], datetime(2018, 1, 1, 12))
    replay_day(conn, olist, date(2018, 1, 2), tmp_path, NO_MOVES)
    # ... so B's customer row starts at the new address, not the CSV one.
    rows = fetch(
        conn,
        "SELECT customer_id, customer_city, customer_zip_code_prefix, updated_at "
        "FROM customers WHERE customer_unique_id = 'P1' ORDER BY 1",
    )
    assert rows == [
        ("c1", "campinas", "13010", datetime(2018, 1, 1, 12)),
        ("c2", "campinas", "13010", datetime(2018, 1, 2, 11)),
    ]


@pytest.mark.postgres
def test_city_move_rerun_changes_nothing(conn, olist):
    initial_load(conn, olist, cutoff=date(2018, 1, 2))
    from ingestion.olist import CityMove

    move = [CityMove("P1", "campinas", "13010", "SP")]
    assert apply_city_moves(conn, move, datetime(2018, 1, 1, 12)) == 1
    assert apply_city_moves(conn, move, datetime(2018, 1, 1, 12)) == 0


def test_review_history_and_daily_files_cover_every_review_once(olist, tmp_path):
    cutoff = date(2018, 1, 5)
    target, written = write_review_history(olist, cutoff, tmp_path)
    assert target.name == "history_before_2018-01-05.csv"

    history = pd.read_csv(target, dtype=str)
    later = olist.reviews[olist.reviews["_creation_day"] >= cutoff]
    assert list(history["review_id"]) == ["r1"]
    assert written == 1
    assert "_creation_day" not in history.columns
    assert written + len(later) == len(olist.reviews)
