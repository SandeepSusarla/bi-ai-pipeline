"""Shared fixtures: a DuckDB stand-in for Snowflake (dlt tests) and a clean Postgres schema."""

import os

import dlt
import duckdb
import pytest


@pytest.fixture
def warehouse(tmp_path):
    """Stands in for Snowflake: make pipelines with .pipeline(), read tables with .query()."""

    class Warehouse:
        path = str(tmp_path / "warehouse.duckdb")

        def pipeline(self, name: str) -> dlt.Pipeline:
            destination = dlt.destinations.duckdb(
                self.path, staging_dataset_name_layout="shop_staging"
            )
            return dlt.pipeline(
                name,
                destination=destination,
                dataset_name=name,
                pipelines_dir=str(tmp_path / "dlt"),
            )

        def query(self, statement: str) -> list[tuple]:
            with duckdb.connect(self.path) as conn:
                return conn.execute(statement).fetchall()

    return Warehouse()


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
