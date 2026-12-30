"""Shared fixtures: a DuckDB stand-in for Snowflake (dlt tests), a clean Postgres schema and the
dbt manifest."""

import json
import os
import subprocess
from pathlib import Path

import dlt
import duckdb
import pytest

DBT_DIR = Path(__file__).resolve().parent.parent / "dbt"
# Dummy profile values: parse never connects.
OFFLINE_ENV = {
    "SNOWFLAKE_ACCOUNT": "offline",
    "SNOWFLAKE_USER": "offline",
    "SNOWFLAKE_WAREHOUSE": "offline",
    "SNOWFLAKE_PRIVATE_KEY_PATH": "/dev/null",
    "PARTNER_HASH_SALT": "offline-dummy-salt-never-used-for-real-keys",
    "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
}


def run_dbt(*args: str, target: Path) -> None:
    subprocess.run(
        ["dbt", *args, "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)],
        check=True,
        capture_output=True,
        env={**os.environ, **OFFLINE_ENV, "DBT_TARGET_PATH": str(target)},
    )


@pytest.fixture(scope="session")
def manifest_path(tmp_path_factory) -> Path:
    target = tmp_path_factory.mktemp("dbt_target")
    if not (DBT_DIR / "dbt_packages" / "dbt_utils").exists():
        run_dbt("deps", target=target)  # downloads dbt_utils from hub.getdbt.com
    run_dbt("parse", "--no-partial-parse", target=target)
    return target / "manifest.json"


@pytest.fixture(scope="session")
def manifest(manifest_path) -> dict:
    return json.loads(manifest_path.read_text())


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
