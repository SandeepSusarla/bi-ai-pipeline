"""on_failure_callback: save what the triage agent needs to explain a failed task.

One JSON file per failure in failures/, with the end of the task's log, because a BashOperator's
exception only says "non-zero exit code". Uses only the standard library, so it is easy to test.
"""

import json
import os
import re
import traceback
from datetime import UTC, datetime
from pathlib import Path

FAILURES_DIR = Path("/opt/pipeline/failures")
LOGS_DIR = Path("/usr/local/airflow/logs")
LOG_LINES = 150
SHOP_DAY_TASKS = ("get_shop_day", "claim_shop_day")  # one in each DAG
SECRET_SETTINGS = ("PASSWORD", "PASSPHRASE", "API_KEY", "SECRET", "TOKEN", "SALT")


def mask_secrets(text: str) -> str:
    """Replace the value of every secret-looking environment variable with ***."""
    for name, value in os.environ.items():
        if any(word in name for word in SECRET_SETTINGS) and len(value) >= 4:
            text = text.replace(value, "***")
    return text


def log_file(ti) -> Path:
    """Where Airflow writes this attempt's log (its default file name template)."""
    folder = LOGS_DIR / f"dag_id={ti.dag_id}" / f"run_id={ti.run_id}" / f"task_id={ti.task_id}"
    return folder / f"attempt={ti.try_number}.log"


def log_tail(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return mask_secrets(path.read_text(errors="replace")).splitlines()[-LOG_LINES:]


def shop_day(ti) -> str | None:
    """The day being processed, left by the run's first task. None if that task itself failed."""
    return next((day for t in SHOP_DAY_TASKS if (day := ti.xcom_pull(task_ids=t))), None)


def build_report(context: dict) -> dict:
    ti = context["ti"]
    error = context.get("exception")
    path = log_file(ti)
    stack = traceback.format_exception(error) if isinstance(error, BaseException) else []
    return {
        "failed_at": datetime.now(UTC).isoformat(),
        "dag_id": ti.dag_id,
        "task_id": ti.task_id,
        "run_id": ti.run_id,
        "shop_day": shop_day(ti),
        "attempt": ti.try_number,
        "error_type": type(error).__name__,
        "error": mask_secrets(str(error)),
        "traceback": mask_secrets("".join(stack)),
        "log_file": str(path),
        "log_tail": log_tail(path),
    }


def record_failure(context: dict) -> None:
    report = build_report(context)
    parts = [report["failed_at"][:19], report["dag_id"], report["task_id"]]
    name = re.sub(r"[^A-Za-z0-9._-]", "-", "__".join(parts))
    path = FAILURES_DIR / f"{name}.json"
    path.write_text(json.dumps(report, indent=2))
    print(f"Failure report: {path}")
