"""Replay the next shop day into Postgres, then announce it with the shop_day Asset."""

from datetime import datetime

from airflow.sdk import dag, task

from include.pipeline import DEFAULT_ARGS, SHOP_DAY, run_module


@dag(
    schedule="@daily",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["shop"],
    doc_md=__doc__,
)
def simulate_shop_day():
    # Prints the day this run owns; the last line of output becomes the task's XCom. A retried or
    # cleared run gets the same day. While the previous day is unfinished it exits with 99, and
    # Airflow skips this task and the rest of the run.
    claim = run_module("claim_shop_day", "ingestion.shop_day", "claim --run-id '{{ run_id }}'")

    replay = run_module(
        "replay_shop_day",
        "ingestion.replay",
        "--date {{ ti.xcom_pull(task_ids='claim_shop_day') }}",
    )

    # When this task succeeds, Airflow records an event on the Asset, and that starts
    # daily_pipeline. `extra` travels with the event and tells it which day.
    @task(outlets=[SHOP_DAY])
    def announce_shop_day(shop_day: str, *, outlet_events):
        outlet_events[SHOP_DAY].extra = {"shop_day": shop_day}

    claim >> replay >> announce_shop_day(claim.output)


simulate_shop_day()
