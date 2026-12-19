"""Fixtures shared by the dlt tests: the real dlt engine, loading into a temporary DuckDB file."""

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
