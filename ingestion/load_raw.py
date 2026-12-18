"""Load the files in the S3 raw zone into Snowflake RAW.OLIST_FILES, and audit every file.

One COPY INTO per table. Snowflake remembers which files it has loaded, so a re-run loads
only new or changed files. A file with an error loads nothing (ON_ERROR = SKIP_FILE), is
recorded in RAW.AUDIT.LOAD_AUDIT, and makes this command exit with code 1.

    uv run python -m ingestion.load_raw
"""

import sys
from dataclasses import astuple, dataclass
from datetime import UTC, datetime

import snowflake.connector
from snowflake.connector import DictCursor, SnowflakeConnection
from snowflake.connector.errors import ProgrammingError

from ingestion import config

# Each table loads from the stage folder with the same name.
TABLES = ["products", "sellers", "geolocation", "category_translation", "reviews"]

COPY_SQL = """
COPY INTO RAW.OLIST_FILES.{table}
FROM @RAW.OLIST_FILES.S3_RAW_STAGE/{folder}/
MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE
INCLUDE_METADATA = (
    _SOURCE_FILE = METADATA$FILENAME,
    _SOURCE_ROW = METADATA$FILE_ROW_NUMBER,
    _LOADED_AT = METADATA$START_SCAN_TIME
)
ON_ERROR = SKIP_FILE
"""

AUDIT_SQL = """
INSERT INTO RAW.AUDIT.LOAD_AUDIT (
    RUN_ID, TABLE_NAME, FILE_NAME, STATUS, ROWS_PARSED, ROWS_LOADED,
    ERRORS_SEEN, FIRST_ERROR, FIRST_ERROR_LINE, QUERY_ID
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


@dataclass
class AuditRow:
    """One row of LOAD_AUDIT. The field order matches the column list in AUDIT_SQL."""

    run_id: str
    table_name: str
    file_name: str | None
    status: str
    rows_parsed: int
    rows_loaded: int
    errors_seen: int
    first_error: str | None
    first_error_line: int | None
    query_id: str | None

    @property
    def failed(self) -> bool:
        return self.status != "LOADED"


def audit_rows(run_id: str, table: str, query_id: str, copy_result: list[dict]) -> list[AuditRow]:
    """Turn COPY INTO's result (one row per file) into audit rows.

    With no new files, COPY returns a single row that has only a `status` column.
    """
    return [
        AuditRow(
            run_id=run_id,
            table_name=table.upper(),
            file_name=row["file"],
            status=row["status"],
            rows_parsed=row["rows_parsed"],
            rows_loaded=row["rows_loaded"],
            errors_seen=row["errors_seen"],
            first_error=row["first_error"],
            first_error_line=row["first_error_line"],
            query_id=query_id,
        )
        for row in copy_result
        if "file" in row
    ]


def load_table(conn: SnowflakeConnection, run_id: str, table: str) -> list[AuditRow]:
    """COPY one table and write its audit rows in the same transaction, so a file is never
    loaded without being audited."""
    with conn.cursor(DictCursor) as cur:
        cur.execute("BEGIN")
        try:
            cur.execute(COPY_SQL.format(table=table.upper(), folder=table))
            rows = audit_rows(run_id, table, cur.sfqid, cur.fetchall())
            if rows:
                cur.executemany(AUDIT_SQL, [astuple(row) for row in rows])
            cur.execute("COMMIT")
            return rows
        except ProgrammingError as error:
            # The statement itself failed (missing table, no access to S3, ...).
            cur.execute("ROLLBACK")
            row = AuditRow(
                run_id, table.upper(), None, "COPY_ERROR", 0, 0, 1, str(error), None, error.sfqid
            )
            cur.execute(AUDIT_SQL, astuple(row))
            return [row]


def main() -> int:
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    failures: list[AuditRow] = []
    with snowflake.connector.connect(**config.snowflake_params()) as conn:
        for table in TABLES:
            rows = load_table(conn, run_id, table)
            loaded = sum(row.rows_loaded for row in rows)
            print(f"  {table:<21} {len(rows):>4} new files  {loaded:>9,} rows loaded")
            failures += [row for row in rows if row.failed]

    for row in failures:
        print(
            f"FAILED {row.table_name} {row.file_name or '(whole COPY)'} "
            f"line {row.first_error_line}: {row.first_error}",
            file=sys.stderr,
        )
    print(f"Run {run_id}: {len(failures)} failures. Details: RAW.AUDIT.LOAD_AUDIT")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
