"""Small database helpers for the shop schema, shared by load_postgres.py and replay.py.

Every function expects a connection whose search_path already points at the target schema
(see config.connect), so the SQL uses unqualified table names.
"""

from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path

import pandas as pd
import psycopg
from psycopg import sql

SCHEMA_SQL = Path(__file__).parent / "sql" / "shop_schema.sql"


def create_tables(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA_SQL.read_text())


def rows_from_df(df: pd.DataFrame, columns: Sequence[str]) -> list[tuple]:
    """DataFrame -> list of tuples psycopg can send: NaN/NaT become None (SQL NULL)."""
    rows = []
    for record in df[list(columns)].itertuples(index=False):
        row = []
        for value in record:
            if value is None or (not isinstance(value, str) and pd.isna(value)):
                row.append(None)
            elif isinstance(value, pd.Timestamp):
                row.append(value.to_pydatetime())
            else:
                row.append(value)
        rows.append(tuple(row))
    return rows


def copy_rows(conn: psycopg.Connection, table: str, columns: Sequence[str], rows: Iterable) -> None:
    """Bulk load with COPY ... FROM STDIN: Postgres's fastest load path, the same idea as
    SQL*Loader direct path or Snowflake COPY INTO."""
    stmt = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns))
    )
    with conn.cursor() as cur, cur.copy(stmt) as copy:
        for row in rows:
            copy.write_row(row)


def upsert_rows(
    conn: psycopg.Connection,
    table: str,
    columns: Sequence[str],
    key: Sequence[str],
    rows: Sequence[tuple],
    update: bool,
) -> None:
    """INSERT ... ON CONFLICT: Postgres's MERGE. With update=False existing rows are left
    alone (DO NOTHING); with update=True every non-key column is overwritten."""
    if not rows:
        return
    cols = sql.SQL(", ").join(map(sql.Identifier, columns))
    keys = sql.SQL(", ").join(map(sql.Identifier, key))
    if update:
        sets = sql.SQL(", ").join(
            sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in columns if c not in key
        )
        action = sql.SQL("DO UPDATE SET {}").format(sets)
    else:
        action = sql.SQL("DO NOTHING")
    stmt = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) {}").format(
        sql.Identifier(table),
        cols,
        sql.SQL(", ").join(sql.Placeholder() * len(columns)),
        keys,
        action,
    )
    with conn.cursor() as cur:
        cur.executemany(stmt, rows)


def last_replayed_day(conn: psycopg.Connection) -> date | None:
    row = conn.execute("SELECT max(replay_date) FROM replay_log").fetchone()
    return row[0] if row else None


def log_day(
    conn: psycopg.Connection,
    day: date,
    orders_inserted: int,
    orders_updated: int,
    reviews_written: int,
    customers_moved: int,
) -> None:
    conn.execute(
        """
        INSERT INTO replay_log
            (replay_date, orders_inserted, orders_updated, reviews_written, customers_moved)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (replay_date) DO UPDATE SET
            orders_inserted = EXCLUDED.orders_inserted,
            orders_updated = EXCLUDED.orders_updated,
            reviews_written = EXCLUDED.reviews_written,
            customers_moved = EXCLUDED.customers_moved,
            run_at = now()
        """,
        (day, orders_inserted, orders_updated, reviews_written, customers_moved),
    )
