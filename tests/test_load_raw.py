"""Tests for the Snowflake load, using a fake connection instead of Snowflake."""

import pytest
from snowflake.connector.errors import ProgrammingError

from ingestion import config, load_raw
from ingestion.load_raw import audit_rows, load_table

LOADED = {
    "file": "s3://b/raw/olist/reviews/2018-01-01.csv",
    "status": "LOADED",
    "rows_parsed": 10,
    "rows_loaded": 10,
    "errors_seen": 0,
    "first_error": None,
    "first_error_line": None,
}
BROKEN = {
    "file": "s3://b/raw/olist/reviews/broken.csv",
    "status": "LOAD_FAILED",
    "rows_parsed": 3,
    "rows_loaded": 0,
    "errors_seen": 1,
    "first_error": "NULL result in a non-nullable column",
    "first_error_line": 3,
}
NO_NEW_FILES = {"status": "Copy executed with 0 files processed."}


class FakeConnection:
    """Acts as both connection and cursor, and records every statement."""

    sfqid = "query-1"

    def __init__(self, copy_result=None, copy_error=None):
        self.copy_result, self.copy_error = copy_result, copy_error
        self.statements: list[str] = []
        self.audited: list[tuple] = []

    def cursor(self, *_args):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, params=None):
        self.statements.append(" ".join(statement.split()[:2]))
        if "COPY INTO" in statement and self.copy_error:
            raise self.copy_error
        if params:
            self.audited.append(params)

    def executemany(self, statement, rows):
        self.statements.append(" ".join(statement.split()[:2]))
        self.audited += rows

    def fetchall(self):
        return self.copy_result


def test_audit_has_one_row_per_file():
    good, bad = audit_rows("run", "reviews", "q", [LOADED, BROKEN])
    assert (good.table_name, good.rows_loaded, good.failed) == ("REVIEWS", 10, False)
    assert (bad.rows_loaded, bad.first_error_line, bad.failed) == (0, 3, True)


def test_no_new_files_gives_no_audit_rows():
    assert audit_rows("run", "reviews", "q", [NO_NEW_FILES]) == []


def test_copy_and_audit_share_one_transaction():
    conn = FakeConnection([LOADED, BROKEN])
    load_table(conn, "run", "reviews")
    assert conn.statements == ["BEGIN", "COPY INTO", "INSERT INTO", "COMMIT"]
    assert len(conn.audited) == 2


def test_failed_copy_statement_is_rolled_back_and_audited():
    conn = FakeConnection(copy_error=ProgrammingError("stage does not exist"))
    (row,) = load_table(conn, "run", "reviews")
    assert conn.statements == ["BEGIN", "COPY INTO", "ROLLBACK", "INSERT INTO"]
    assert row.status == "COPY_ERROR" and row.failed
    assert "stage does not exist" in row.first_error


@pytest.mark.parametrize(("result", "exit_code"), [([LOADED], 0), ([BROKEN], 1)])
def test_exit_code_reports_failures(monkeypatch, result, exit_code):
    monkeypatch.setattr(config, "snowflake_params", dict)
    monkeypatch.setattr(load_raw.snowflake.connector, "connect", lambda **_: FakeConnection(result))
    assert load_raw.main() == exit_code


def test_missing_setting_is_named(monkeypatch):
    monkeypatch.delenv("SNOWFLAKE_ACCOUNT", raising=False)
    with pytest.raises(RuntimeError, match="SNOWFLAKE_ACCOUNT"):
        config.snowflake_params()
