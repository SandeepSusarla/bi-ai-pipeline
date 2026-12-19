"""Tests for the shop load: a SQLite file plays the Postgres shop, DuckDB plays Snowflake."""

from decimal import Decimal

import pytest
import sqlalchemy as sa

from ingestion.load_shop import PRIMARY_KEYS, shop_source
from ingestion.run_log import run_pipeline
from tests.fakes import FakeSnowflake

DAY1, DAY2 = "2018-01-01 10:00:00.000000", "2018-01-02 09:00:00.000000"

SHOP_SQL = f"""
CREATE TABLE customers (customer_id TEXT PRIMARY KEY, customer_zip_code_prefix TEXT,
    customer_city TEXT, updated_at TIMESTAMP NOT NULL);
CREATE TABLE orders (order_id TEXT PRIMARY KEY, order_status TEXT, updated_at TIMESTAMP NOT NULL);
CREATE TABLE order_items (order_id TEXT, order_item_id INTEGER, price NUMERIC(10, 2),
    updated_at TIMESTAMP NOT NULL, PRIMARY KEY (order_id, order_item_id));
CREATE TABLE order_payments (order_id TEXT, payment_sequential INTEGER,
    payment_value NUMERIC(10, 2), updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY (order_id, payment_sequential));
INSERT INTO customers VALUES ('c1', '01310', 'sao paulo', '{DAY1}');
INSERT INTO orders VALUES ('A', 'created', '{DAY1}'), ('B', 'created', '{DAY1}');
INSERT INTO order_items VALUES ('A', 1, 10.50, '{DAY1}'), ('A', 2, 5.25, '{DAY1}'),
    ('B', 1, 7.00, '{DAY1}');
INSERT INTO order_payments VALUES ('A', 1, 15.75, '{DAY1}'), ('B', 1, 3.00, '{DAY1}'),
    ('B', 2, 4.00, '{DAY1}')
"""
FIRST_LOAD = {"customers": 1, "orders": 2, "order_items": 3, "order_payments": 3}
NOTHING = dict.fromkeys(FIRST_LOAD, 0)


def execute(engine, script):
    with engine.begin() as conn:
        for statement in script.split(";"):
            conn.execute(sa.text(statement))


@pytest.fixture
def shop(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'shop.sqlite'}")
    execute(engine, SHOP_SQL)
    yield engine
    engine.dispose()


def load(warehouse, shop, full=False):
    source = shop_source(shop, None)
    return run_pipeline(
        FakeSnowflake(), warehouse.pipeline("shop"), source, list(PRIMARY_KEYS), full
    )


def test_first_load_takes_everything_and_composite_keys_keep_every_row(warehouse, shop):
    assert load(warehouse, shop) == FIRST_LOAD
    assert warehouse.query(
        "SELECT order_id, order_item_id, price FROM shop.order_items ORDER BY 1, 2"
    ) == [("A", 1, Decimal("10.50")), ("A", 2, Decimal("5.25")), ("B", 1, Decimal("7.00"))]
    assert warehouse.query(
        "SELECT order_id, payment_sequential FROM shop.order_payments ORDER BY 1, 2"
    ) == [("A", 1), ("B", 1), ("B", 2)]
    assert warehouse.query("SELECT customer_zip_code_prefix FROM shop.customers") == [("01310",)]


def test_second_load_takes_only_changed_rows_and_updates_in_place(warehouse, shop):
    load(warehouse, shop)
    assert load(warehouse, shop) == NOTHING

    execute(
        shop,
        f"UPDATE orders SET order_status = 'shipped', updated_at = '{DAY2}' WHERE order_id = 'A';"
        f"INSERT INTO orders VALUES ('C', 'created', '{DAY2}');"
        f"INSERT INTO order_items VALUES ('C', 1, 9.99, '{DAY2}')",
    )
    assert load(warehouse, shop) == {**NOTHING, "orders": 2, "order_items": 1}
    assert warehouse.query("SELECT order_id, order_status FROM shop.orders ORDER BY 1") == [
        ("A", "shipped"),
        ("B", "created"),
        ("C", "created"),
    ]


def test_a_new_row_with_the_same_updated_at_as_the_last_one_is_not_missed(warehouse, shop):
    load(warehouse, shop)
    execute(shop, f"INSERT INTO orders VALUES ('C', 'created', '{DAY1}')")
    assert load(warehouse, shop) == {**NOTHING, "orders": 1}


def test_rows_read_by_a_run_that_never_finished_are_read_again(warehouse, shop):
    # Extract moves the local cursor forward; then the process dies before loading.
    warehouse.pipeline("shop").extract(shop_source(shop, None))
    assert load(warehouse, shop) == FIRST_LOAD


def test_full_reloads_after_the_source_was_reset(warehouse, shop):
    load(warehouse, shop)
    execute(shop, "DELETE FROM orders WHERE order_id = 'B'")
    assert load(warehouse, shop, full=True) == {**FIRST_LOAD, "orders": 1}
    assert warehouse.query("SELECT order_id FROM shop.orders") == [("A",)]
