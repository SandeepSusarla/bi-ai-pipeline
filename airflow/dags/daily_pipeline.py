"""Load one shop day into Snowflake, build and test the dbt models, check the result, then post
what changed."""

from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.sensors.filesystem import FileSensor
from airflow.sdk import Param, dag, task
from cosmos import DbtTaskGroup, ExecutionConfig, ProfileConfig, ProjectConfig, RenderConfig
from cosmos.constants import InvocationMode, LoadMode, TestBehavior

from include.failure_report import keep_run_results
from include.pipeline import DEFAULT_ARGS, PIPELINE_DIR, SHOP_DAY, VENV_BIN, run_module

DBT_DIR = PIPELINE_DIR / "dbt"
DAY = "{{ ti.xcom_pull(task_ids='get_shop_day') }}"


@dag(
    schedule=[SHOP_DAY],
    start_date=datetime(2026, 12, 1),
    catchup=False,
    # Days must run in order: the customer snapshot records one address change per run.
    max_active_runs=1,
    # Each dbt task is a process of a few hundred MB, and WSL has 6.6 GB.
    max_active_tasks=3,
    default_args=DEFAULT_ARGS,
    params={
        "shop_day": Param(
            None, type=["null", "string"], format="date", description="Only for a manual run"
        )
    },
    tags=["shop"],
    doc_md=__doc__,
)
def daily_pipeline():
    @task
    def get_shop_day(*, params, triggering_asset_events) -> str:
        """The day in the Asset event that started this run, or the parameter of a manual run."""
        days = {event.extra["shop_day"] for event in triggering_asset_events[SHOP_DAY]}
        if not days and params["shop_day"]:
            days = {params["shop_day"]}
        if len(days) != 1:
            raise ValueError(f"Expected exactly one shop day, got {sorted(days)}")
        return days.pop()

    # "reschedule" frees the worker slot between checks.
    wait_for_reviews = FileSensor(
        task_id="wait_for_reviews",
        filepath=f"{PIPELINE_DIR}/landing/reviews/{DAY}.csv",
        poke_interval=30,
        timeout=timedelta(minutes=30),
        mode="reschedule",
    )

    load_shop = run_module("load_shop", "ingestion.load_shop")
    load_fx = run_module("load_fx", "ingestion.load_fx")
    upload_s3 = run_module("upload_s3", "ingestion.upload_s3")
    load_raw = run_module("load_raw", "ingestion.load_raw")

    # Cosmos turns every dbt model into a task, in the order of the ref() calls. That puts
    # snap_customers before dim_customers without us saying so.
    dbt = DbtTaskGroup(
        group_id="dbt",
        project_config=ProjectConfig(
            manifest_path=DBT_DIR / "target" / "manifest.json",
            project_name="bi_ai_pipeline",
            install_dbt_deps=False,  # make dbt-deps already installed dbt/dbt_packages
        ),
        profile_config=ProfileConfig(
            profile_name="bi_ai_pipeline",
            target_name="dev",
            profiles_yml_filepath=DBT_DIR / "profiles.yml",
        ),
        execution_config=ExecutionConfig(
            dbt_project_path=DBT_DIR,
            dbt_executable_path=VENV_BIN / "dbt",
            invocation_mode=InvocationMode.SUBPROCESS,
        ),
        render_config=RenderConfig(
            load_method=LoadMode.DBT_MANIFEST,
            test_behavior=TestBehavior.AFTER_EACH,
            # A test on two models (a fact's key exists in a dimension) runs once both are built.
            should_detach_multiple_parents_tests=True,
            emit_datasets=False,
        ),
        # By default Cosmos saves each model's compiled SQL in Airflow's database and shows it in
        # the UI. The SQL of int_partner_deliveries contains the partner salt.
        # The callback saves dbt's list of failed tests for the triage agent.
        operator_args={"should_store_compiled_sql": False, "callback": keep_run_results},
    )

    # Deterministic checks: a retry would give the same answer.
    qa = run_module("qa", "tests.qa.phase4_checks", retries=0)

    # dbt/ is mounted read-only, so the results and logs go to /tmp.
    source_freshness = BashOperator(
        task_id="source_freshness",
        bash_command=(
            f"{VENV_BIN}/dbt source freshness --project-dir {DBT_DIR} --profiles-dir {DBT_DIR}"
        ),
        env={"DBT_TARGET_PATH": "/tmp/dbt-freshness", "DBT_LOG_PATH": "/tmp/dbt-freshness"},
        append_env=True,
    )

    # Lets simulate_shop_day claim the next day.
    complete_day = run_module("complete_shop_day", "ingestion.shop_day", f"complete --date {DAY}")

    # Last, so a failed digest never holds up the next day. A second run would post twice.
    daily_digest = run_module("daily_digest", "apps.digest.digest", f"--date {DAY}", retries=0)

    loads = [load_shop, load_fx, upload_s3]
    get_shop_day() >> wait_for_reviews >> loads >> load_raw
    load_raw >> dbt >> qa >> source_freshness >> complete_day >> daily_digest


daily_pipeline()
