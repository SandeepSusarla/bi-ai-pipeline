"""Replay one Olist day (or a range of days) into the shop schema, as if the shop were live.

For each day it:
  1. moves 0-3 customers to another city in their state (to test SCD Type 2 later),
  2. inserts the orders placed that day, with their customers, items and payments,
  3. updates the status/timestamps of earlier orders that had an event that day,
  4. writes that day's reviews to landing/reviews/<date>.csv,
  5. records the day in replay_log.

Days must be replayed in order. Re-running the latest day is safe (idempotent).

    uv run python -m ingestion.replay --date 2018-01-01 [--to 2018-01-31]
"""

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg

from ingestion import config, shop_db
from ingestion.load_postgres import LOAD_ORDER, TABLE_COLUMNS, build_rows
from ingestion.olist import (
    ORDER_COLUMNS,
    CityMove,
    OlistData,
    cities_by_state,
    day_bounds,
    load_olist,
    order_state_as_of,
    orders_changed_on,
    orders_placed_on,
    pick_city_moves,
    reviews_created_on,
)

PRIMARY_KEYS = {
    "customers": ["customer_id"],
    "orders": ["order_id"],
    "order_items": ["order_id", "order_item_id"],
    "order_payments": ["order_id", "payment_sequential"],
}


@dataclass
class DaySummary:
    day: date
    orders_inserted: int
    orders_updated: int
    reviews_written: int
    customers_moved: int


def check_day_is_next(conn: psycopg.Connection, day: date) -> None:
    """Allow only the next day or a re-run of the latest one. Going back would undo later
    status changes; skipping a day would lose its events."""
    last = shop_db.last_replayed_day(conn)
    if last is None:
        raise RuntimeError("replay_log is empty: run `make load-pg` first.")
    if day not in (last, last + timedelta(days=1)):
        raise RuntimeError(
            f"Cannot replay {day}: last replayed day is {last}. "
            f"Next allowed day is {last + timedelta(days=1)} (or re-run {last})."
        )


def apply_city_moves(conn: psycopg.Connection, moves: list[CityMove], when: datetime) -> int:
    """Move every customer_id row of each person; returns rows changed. The WHERE clause
    skips rows already at the new address, so a re-run changes nothing."""
    changed = 0
    for move in moves:
        cur = conn.execute(
            """
            UPDATE customers
            SET customer_city = %s, customer_zip_code_prefix = %s, customer_state = %s,
                updated_at = %s
            WHERE customer_unique_id = %s
              AND (customer_city, customer_zip_code_prefix, customer_state)
                  IS DISTINCT FROM (%s, %s, %s)
            """,
            (
                move.new_city,
                move.new_zip_code_prefix,
                move.new_state,
                when,
                move.customer_unique_id,
                move.new_city,
                move.new_zip_code_prefix,
                move.new_state,
            ),
        )
        changed += cur.rowcount
    return changed


def move_candidates(conn: psycopg.Connection, before: datetime) -> list[tuple[str, str]]:
    """People already known to the shop before `before`, sorted so the pick is deterministic."""
    return conn.execute(
        """
        SELECT DISTINCT ON (customer_unique_id) customer_unique_id, customer_state
        FROM customers
        WHERE created_at < %s
        ORDER BY customer_unique_id, customer_id
        """,
        (before,),
    ).fetchall()


def current_addresses(conn: psycopg.Connection, unique_ids: list[str]) -> dict[str, tuple]:
    """Latest (zip, city, state) per person, so a returning customer's new customer_id row
    starts at the address they moved to, not the one in the CSV."""
    rows = conn.execute(
        """
        SELECT DISTINCT ON (customer_unique_id)
            customer_unique_id, customer_zip_code_prefix, customer_city, customer_state
        FROM customers
        WHERE customer_unique_id = ANY(%s)
        ORDER BY customer_unique_id, updated_at DESC
        """,
        (unique_ids,),
    ).fetchall()
    return {r[0]: r[1:] for r in rows}


def write_reviews(data: OlistData, day: date, landing_dir: Path) -> int:
    """Write the day's reviews to landing/reviews/<date>.csv (header only if none).
    Written to a temp file then renamed, so a reader never sees half a file."""
    reviews = reviews_created_on(data.reviews, day)
    target = landing_dir / "reviews" / f"{day.isoformat()}.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".csv.tmp")
    reviews.to_csv(tmp, index=False)
    tmp.replace(target)
    return len(reviews)


def replay_day(
    conn: psycopg.Connection,
    data: OlistData,
    day: date,
    landing_dir: Path,
    city_pool: dict | None = None,
) -> DaySummary:
    """Apply one day to the database (one transaction), then write the reviews file."""
    check_day_is_next(conn, day)
    start, end = day_bounds(day)
    city_pool = city_pool if city_pool is not None else cities_by_state(data.customers)

    # 1. Customer moves happen mid-day, before the day's new orders.
    moves = pick_city_moves(day, move_candidates(conn, start), city_pool)
    apply_city_moves(conn, moves, start + timedelta(hours=12))

    # 2. New orders, as they stood at the end of the day.
    new_orders = orders_placed_on(data.orders, day)
    rows = build_rows(data, new_orders, end)
    customer_rows = rows["customers"]
    addresses = current_addresses(conn, [r[1] for r in customer_rows])
    rows["customers"] = [
        (r[0], r[1], *addresses[r[1]], *r[5:]) if r[1] in addresses else r for r in customer_rows
    ]
    for table in LOAD_ORDER:
        shop_db.upsert_rows(
            conn,
            table,
            TABLE_COLUMNS[table],
            PRIMARY_KEYS[table],
            rows[table],
            update=(table == "orders"),
        )

    # 3. Earlier orders with an event today: recompute their state as of end of day.
    changed = orders_changed_on(data.orders, day)
    updates = [order_state_as_of(o, end) for o in changed.to_dict("records")]
    order_cols = ORDER_COLUMNS + ["created_at", "updated_at"]
    shop_db.upsert_rows(
        conn,
        "orders",
        order_cols,
        ["order_id"],
        [tuple(u[c] for c in order_cols) for u in updates],
        update=True,
    )

    summary = DaySummary(
        day=day,
        orders_inserted=len(rows["orders"]),
        orders_updated=len(updates),
        reviews_written=len(reviews_created_on(data.reviews, day)),
        customers_moved=len(moves),
    )
    shop_db.log_day(
        conn,
        day,
        summary.orders_inserted,
        summary.orders_updated,
        summary.reviews_written,
        summary.customers_moved,
    )
    conn.commit()

    # 4. File after the commit: if it fails, re-running the day is safe.
    write_reviews(data, day, landing_dir)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--date", type=date.fromisoformat, required=True, help="day to replay")
    parser.add_argument("--to", type=date.fromisoformat, help="replay every day up to this one")
    parser.add_argument("--schema", default=config.SHOP_SCHEMA)
    args = parser.parse_args()

    data = load_olist(config.OLIST_DIR)
    city_pool = cities_by_state(data.customers)
    day, last = args.date, args.to or args.date
    with config.connect(args.schema) as conn:
        while day <= last:
            s = replay_day(conn, data, day, config.LANDING_DIR, city_pool)
            print(
                f"{s.day}  inserted={s.orders_inserted:>4}  updated={s.orders_updated:>4}  "
                f"reviews={s.reviews_written:>4}  moved={s.customers_moved}"
            )
            day += timedelta(days=1)


if __name__ == "__main__":
    main()
