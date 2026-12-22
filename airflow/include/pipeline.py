"""What both DAGs share: paths, the Asset, retry settings and a helper to run our scripts."""

from datetime import timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import Asset

from include.failure_report import record_failure

PIPELINE_DIR = Path("/opt/pipeline")
VENV_BIN = Path("/opt/pipeline-venv/bin")  # dbt, dlt and the loaders, from uv.lock

# "A shop day has been replayed." simulate_shop_day emits it, daily_pipeline waits for it.
SHOP_DAY = Asset(name="shop_day", uri="shop://replay/shop_day")

DEFAULT_ARGS = {
    "owner": "data-engineering",
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
    "execution_timeout": timedelta(minutes=15),
    "on_failure_callback": record_failure,  # after the last retry only
}


def run_module(task_id: str, module: str, arguments: str = "", **kwargs) -> BashOperator:
    """A task that runs `python -m <module>` in the pipeline's venv, like the make targets do."""
    return BashOperator(
        task_id=task_id,
        bash_command=f"{VENV_BIN}/python -m {module} {arguments}".strip(),
        cwd=str(PIPELINE_DIR),
        env={"PYTHONPATH": str(PIPELINE_DIR)},  # instead of Airflow's own
        append_env=True,
        **kwargs,
    )
