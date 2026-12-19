"""Run a dlt pipeline and record the run in RAW.AUDIT.PIPELINE_RUNS.

The row is written as RUNNING before the load and updated to SUCCEEDED or FAILED after it.
A row that stays RUNNING means the process was killed.
"""

import json
import uuid

import dlt
from snowflake.connector import SnowflakeConnection

START_SQL = """
INSERT INTO RAW.AUDIT.PIPELINE_RUNS (RUN_ID, PIPELINE_NAME, STARTED_AT, STATUS)
VALUES (%s, %s, CURRENT_TIMESTAMP(), 'RUNNING')
"""

FINISH_SQL = """
UPDATE RAW.AUDIT.PIPELINE_RUNS
SET ENDED_AT = CURRENT_TIMESTAMP(), STATUS = %s, ROWS_PER_TABLE = PARSE_JSON(%s), ERROR_MESSAGE = %s
WHERE RUN_ID = %s
"""


def run_pipeline(
    conn: SnowflakeConnection, pipeline: dlt.Pipeline, source, tables: list[str], full: bool = False
) -> dict[str, int]:
    """Run `pipeline` with an audit row, and return the rows sent per table.

    `full` drops the source's tables and its saved cursor first, then loads everything.
    """
    run_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute(START_SQL, (run_id, pipeline.pipeline_name))
        try:
            rows = _load(pipeline, source, tables, full)
        except BaseException as error:  # also Ctrl-C: the row must not stay RUNNING
            message = f"{type(error).__name__}: {error}"[:5000]
            cur.execute(FINISH_SQL, ("FAILED", None, message, run_id))
            raise
        cur.execute(FINISH_SQL, ("SUCCEEDED", json.dumps(rows), None, run_id))
    return rows


def _load(pipeline: dlt.Pipeline, source, tables: list[str], full: bool) -> dict[str, int]:
    # Forget the local copy of the state, so dlt restores it from Snowflake. After a failed
    # load the local cursor can be ahead of the data that arrived; Snowflake's never is.
    pipeline = pipeline.drop()
    pipeline.run(source, refresh="drop_sources" if full else None).raise_on_failed_jobs()
    counts = pipeline.last_trace.last_normalize_info.row_counts
    return {table: counts.get(table, 0) for table in tables}


def print_rows(rows: dict[str, int]) -> None:
    for table, n in rows.items():
        print(f"  {table:<15} {n:>7,} rows loaded")
