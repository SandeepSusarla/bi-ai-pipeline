"""Load new and changed rows of the Postgres shop tables into Snowflake RAW.SHOP with dlt.

dlt remembers the highest updated_at it has loaded per table, reads only rows from there on,
and merges them on the primary key.

    uv run python -m ingestion.load_shop [--full]
"""

import argparse

import dlt
import psycopg
import snowflake.connector
import sqlalchemy as sa
from dlt.sources.sql_database import sql_database

from ingestion import config
from ingestion.run_log import print_rows, run_pipeline

PRIMARY_KEYS = {
    "customers": ["customer_id"],
    "orders": ["order_id"],
    "order_items": ["order_id", "order_item_id"],
    "order_payments": ["order_id", "payment_sequential"],
}


def postgres_engine() -> sa.Engine:
    """SQLAlchemy engine (dlt's sql_database needs one) that can only read."""
    return sa.create_engine(
        "postgresql+psycopg://",
        creator=lambda: psycopg.connect(
            config.postgres_conninfo(), options="-c default_transaction_read_only=on"
        ),
    )


def shop_source(engine: sa.Engine, schema: str | None):
    """The four tables, each with its key, merge loading and a cursor on updated_at."""
    source = sql_database(
        engine,
        schema=schema,
        table_names=list(PRIMARY_KEYS),
        # Copy lengths and precision too, so NUMERIC(10,2) becomes NUMBER(10,2).
        reflection_level="full_with_precision",
    )
    for table, key in PRIMARY_KEYS.items():
        source.resources[table].apply_hints(
            primary_key=key,
            write_disposition="merge",
            incremental=dlt.sources.incremental("updated_at"),
        )
    return source


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--full", action="store_true", help="drop RAW.SHOP's tables and cursor, then reload"
    )
    args = parser.parse_args()

    pipeline = dlt.pipeline("shop", destination=config.dlt_snowflake(), dataset_name="shop")
    source = shop_source(postgres_engine(), config.SHOP_SCHEMA)
    with snowflake.connector.connect(**config.snowflake_params()) as conn:
        print_rows(run_pipeline(conn, pipeline, source, list(PRIMARY_KEYS), args.full))


if __name__ == "__main__":
    main()
