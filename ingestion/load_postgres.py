"""Initial load of the Olist order tables into the Postgres `shop` schema.

Loads every order placed before --cutoff (default 2018-01-01), as it looked at that moment:
later events are hidden and the status reflects only what had happened. replay.py then
releases the following days one at a time.

Reviews are files, not tables, so the ones created before the cutoff go to one history file,
landing/reviews/history_before_<cutoff>.csv. --review-history-only writes just that file.

    uv run python -m ingestion.load_postgres [--cutoff 2018-01-01] [--reset]
    uv run python -m ingestion.load_postgres --review-history-only [--cutoff 2018-01-01]
"""

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import psycopg
from psycopg import sql

from ingestion import config, shop_db
from ingestion.olist import (
    CUSTOMER_COLUMNS,
    ITEM_COLUMNS,
    ORDER_COLUMNS,
    PAYMENT_COLUMNS,
    OlistData,
    load_olist,
    order_state_as_of,
    orders_placed_before,
    reviews_created_before,
)

AUDIT_COLUMNS = ["created_at", "updated_at"]


def build_rows(data: OlistData, orders: pd.DataFrame, cutoff: datetime) -> dict[str, list[tuple]]:
    """Rows for customers, orders, items and payments of `orders`, as of `cutoff`.

    Shared by the initial load and replay: a new order's customer, items and payments get
    the order's purchase time as created_at / updated_at.
    """
    states = [order_state_as_of(o, cutoff) for o in orders.to_dict("records")]
    states = [s for s in states if s is not None]
    order_rows = [tuple(s[c] for c in ORDER_COLUMNS + AUDIT_COLUMNS) for s in states]

    placed_at = pd.DataFrame(
        {
            "order_id": [s["order_id"] for s in states],
            "customer_id": [s["customer_id"] for s in states],
            "created_at": [s["created_at"] for s in states],
        }
    )
    placed_at["updated_at"] = placed_at["created_at"]

    customers = data.customers.merge(placed_at[["customer_id", *AUDIT_COLUMNS]], on="customer_id")
    items = data.items.merge(placed_at[["order_id", *AUDIT_COLUMNS]], on="order_id")
    payments = data.payments.merge(placed_at[["order_id", *AUDIT_COLUMNS]], on="order_id")
    return {
        "customers": shop_db.rows_from_df(customers, CUSTOMER_COLUMNS + AUDIT_COLUMNS),
        "orders": order_rows,
        "order_items": shop_db.rows_from_df(items, ITEM_COLUMNS + AUDIT_COLUMNS),
        "order_payments": shop_db.rows_from_df(payments, PAYMENT_COLUMNS + AUDIT_COLUMNS),
    }


TABLE_COLUMNS = {
    "customers": CUSTOMER_COLUMNS + AUDIT_COLUMNS,
    "orders": ORDER_COLUMNS + AUDIT_COLUMNS,
    "order_items": ITEM_COLUMNS + AUDIT_COLUMNS,
    "order_payments": PAYMENT_COLUMNS + AUDIT_COLUMNS,
}
# Parents before children, so the foreign keys are satisfied.
LOAD_ORDER = ["customers", "orders", "order_items", "order_payments"]


def initial_load(conn: psycopg.Connection, data: OlistData, cutoff: date) -> dict[str, int]:
    """Create the tables and COPY everything placed before `cutoff`, in one transaction."""
    cutoff_ts = datetime.combine(cutoff, datetime.min.time())
    shop_db.create_tables(conn)
    if conn.execute("SELECT count(*) FROM orders").fetchone()[0] > 0:
        raise RuntimeError("shop.orders already has data. Re-run with --reset to start over.")

    rows = build_rows(data, orders_placed_before(data.orders, cutoff_ts), cutoff_ts)
    for table in LOAD_ORDER:
        shop_db.copy_rows(conn, table, TABLE_COLUMNS[table], rows[table])
    # The day before the cutoff counts as "already replayed", so replay starts at the cutoff.
    shop_db.log_day(conn, cutoff - timedelta(days=1), len(rows["orders"]), 0, 0, 0)
    conn.commit()
    return {table: len(r) for table, r in rows.items()}


def write_review_file(reviews: pd.DataFrame, target: Path) -> None:
    """Write reviews to `target`, header included even if there are none.
    Written to a temp file then renamed, so a reader never sees half a file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".csv.tmp")
    reviews.to_csv(tmp, index=False)
    tmp.replace(target)


def write_review_history(data: OlistData, cutoff: date, landing_dir: Path) -> tuple[Path, int]:
    """One file with every review created before `cutoff`; replay writes the later days."""
    reviews = reviews_created_before(data.reviews, cutoff)
    target = landing_dir / "reviews" / f"history_before_{cutoff.isoformat()}.csv"
    write_review_file(reviews, target)
    return target, len(reviews)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--cutoff",
        type=date.fromisoformat,
        default=date(2018, 1, 1),
        help="load orders placed before this date (default 2018-01-01)",
    )
    parser.add_argument("--schema", default=config.SHOP_SCHEMA)
    parser.add_argument("--reset", action="store_true", help="drop the schema first (deletes data)")
    parser.add_argument(
        "--review-history-only",
        action="store_true",
        help="write the review history file and leave the database alone",
    )
    args = parser.parse_args()
    if args.reset and args.review_history_only:
        parser.error("--reset and --review-history-only can't be combined")

    if args.review_history_only:
        data = load_olist(config.OLIST_DIR)
        target, n = write_review_history(data, args.cutoff, config.LANDING_DIR)
        print(f"Wrote {n:,} reviews to {target}")
        return

    if args.reset:
        with psycopg.connect(config.postgres_conninfo()) as conn:
            conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(args.schema))
            )

    data = load_olist(config.OLIST_DIR)
    with config.connect(args.schema) as conn:
        counts = initial_load(conn, data, args.cutoff)
    print(f"Loaded schema {args.schema} with orders placed before {args.cutoff}:")
    for table, n in counts.items():
        print(f"  {table:<15} {n:>7,} rows")
    target, n = write_review_history(data, args.cutoff, config.LANDING_DIR)
    print(f"Wrote {n:,} reviews to {target}")


if __name__ == "__main__":
    main()
