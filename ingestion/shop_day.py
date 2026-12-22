"""Decide which shop day an Airflow run replays, and record when its pipeline has finished.

Airflow's own run dates are no help: the shop lives in 2016-2018. So each run claims a day here.

    uv run python -m ingestion.shop_day claim --run-id <airflow run id>   # prints the day
    uv run python -m ingestion.shop_day complete --date 2018-01-11

`claim` exits with code 99 when the previous day is not completed yet. Airflow's BashOperator
turns that code into "skipped".
"""

import argparse
import sys
from datetime import date, timedelta

import psycopg

from ingestion import config, shop_db

SKIP_EXIT_CODE = 99


class DayInProgress(Exception):
    """The previous shop day has not finished daily_pipeline yet."""


def claim_day(conn: psycopg.Connection, run_id: str) -> date:
    """Return the run's day: the one it already owns, or else the day after the last replayed."""
    owned = conn.execute("SELECT shop_day FROM day_runs WHERE run_id = %s", (run_id,)).fetchone()
    if owned:
        return owned[0]

    # Two days in one dbt run would merge two address changes into one snapshot version.
    unfinished = conn.execute(
        "SELECT shop_day, run_id FROM day_runs WHERE completed_at IS NULL ORDER BY shop_day"
    ).fetchone()
    if unfinished:
        raise DayInProgress(f"{unfinished[0]} (claimed by run {unfinished[1]}) is not completed.")

    last = shop_db.last_replayed_day(conn)
    if last is None:
        raise RuntimeError("replay_log is empty: run `make load-pg` first.")
    day = last + timedelta(days=1)
    conn.execute("INSERT INTO day_runs (shop_day, run_id) VALUES (%s, %s)", (day, run_id))
    conn.commit()
    return day


def complete_day(conn: psycopg.Connection, day: date) -> bool:
    """Mark the day as completed. False if no run claimed it (a day replayed by hand)."""
    cur = conn.execute("UPDATE day_runs SET completed_at = now() WHERE shop_day = %s", (day,))
    conn.commit()
    return cur.rowcount == 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    claim = commands.add_parser("claim", help="print the day this run must replay")
    claim.add_argument("--run-id", required=True)
    complete = commands.add_parser("complete", help="record that the day reached the marts")
    complete.add_argument("--date", type=date.fromisoformat, required=True)
    args = parser.parse_args()

    with config.connect() as conn:
        shop_db.create_tables(conn)  # adds day_runs to a shop schema made before it existed
        conn.commit()
        if args.command == "complete":
            claimed = complete_day(conn, args.date)
            print(f"{args.date} completed" + ("" if claimed else " (no Airflow run claimed it)"))
            return 0
        try:
            print(claim_day(conn, args.run_id))  # the last line of output becomes the task's XCom
        except DayInProgress as reason:
            print(f"Skipping: {reason}", file=sys.stderr)
            return SKIP_EXIT_CODE
    return 0


if __name__ == "__main__":
    sys.exit(main())
