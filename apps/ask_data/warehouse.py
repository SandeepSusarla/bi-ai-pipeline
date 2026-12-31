"""Runs guarded queries in Snowflake as ASKDATA_SVC (role REPORTER: the marts, read-only)."""

import datetime as dt
import json
import os
from dataclasses import dataclass
from decimal import Decimal

from apps.ask_data.guard import GuardedQuery, check_runnable
from apps.ask_data.settings import STATEMENT_TIMEOUT_S, require_env

DATA_WINDOW_SQL = """
SELECT
    (SELECT MIN(PURCHASE_DATE) FROM ANALYTICS.MARTS.FCT_ORDERS) AS FIRST_PURCHASE_DATE,
    (SELECT MAX(PURCHASE_DATE) FROM ANALYTICS.MARTS.FCT_ORDERS) AS LAST_PURCHASE_DATE,
    (
        SELECT CONVERT_TIMEZONE('UTC', MAX(LAST_ALTERED))::TIMESTAMP_NTZ(0)
        FROM ANALYTICS.INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = 'MARTS'
    ) AS MARTS_BUILT_AT_UTC
"""


@dataclass(frozen=True)
class Result:
    columns: list[str]
    rows: list[list]

    def to_dict(self) -> dict:
        return {"columns": self.columns, "rows": self.rows}


def _plain(value):
    """Numbers and text that JSON can hold. Decimals keep at most 6 digits after the point."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else round(float(value), 6)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


class Warehouse:
    """One connection, opened at the first query and reused."""

    def __init__(self, app: str = "ask_data"):
        self.app = app
        self._connection = None

    def _connect(self):
        import snowflake.connector  # slow to import, and tests don't need it

        params = {
            "account": require_env("SNOWFLAKE_ACCOUNT"),
            "user": require_env("ASK_SNOWFLAKE_USER"),
            "role": "REPORTER",
            "warehouse": require_env("SNOWFLAKE_WAREHOUSE"),
            "authenticator": "SNOWFLAKE_JWT",
            "private_key_file": require_env("ASK_SNOWFLAKE_PRIVATE_KEY_PATH"),
            "enable_server_session_keep_alive_auto_detection": False,
            "session_parameters": {
                "STATEMENT_TIMEOUT_IN_SECONDS": STATEMENT_TIMEOUT_S,
                "QUERY_TAG": json.dumps({"app": self.app}),
            },
        }
        if passphrase := os.getenv("ASK_SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"):
            params["private_key_file_pwd"] = passphrase
        connection = snowflake.connector.connect(**params)
        connection.cursor().execute("USE SECONDARY ROLES NONE")
        return connection

    def run(self, query: GuardedQuery) -> Result:
        """Run SQL that came out of guard(). It is checked once more, so nothing can slip in."""
        if not isinstance(query, GuardedQuery):
            raise TypeError("run() takes a GuardedQuery from guard(), not text")
        check_runnable(query.sql)
        if self._connection is None or self._connection.is_closed():
            self._connection = self._connect()
        cursor = self._connection.cursor()
        try:
            cursor.execute(query.sql)
            columns = [column[0] for column in cursor.description]
            return Result(columns, [[_plain(v) for v in row] for row in cursor.fetchall()])
        finally:
            cursor.close()

    def data_window(self) -> Result:
        """Our own fixed query, not an agent's: which days the data covers and when it was built."""
        if self._connection is None or self._connection.is_closed():
            self._connection = self._connect()
        cursor = self._connection.cursor()
        try:
            cursor.execute(DATA_WINDOW_SQL)
            return Result(
                [column[0] for column in cursor.description],
                [[_plain(value) for value in cursor.fetchone()]],
            )
        finally:
            cursor.close()

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None
