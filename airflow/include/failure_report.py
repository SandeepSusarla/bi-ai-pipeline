"""on_failure_callback: save what the triage agent needs to explain a failed task, then start it.

One JSON file per failure in failures/, with the end of the task's log, because a BashOperator's
exception only says "non-zero exit code". Uses only the standard library, so it is easy to test.
The agent runs in the pipeline's own Python (agents/triage/), as a separate process with a time
limit: whatever goes wrong there, the task's own failure stays as it is.
"""

import json
import os
import re
import subprocess
import traceback
from datetime import UTC, datetime
from pathlib import Path

FAILURES_DIR = Path("/opt/pipeline/failures")
LOGS_DIR = Path("/usr/local/airflow/logs")
LOG_LINES = 150
SHOP_DAY_TASKS = ("get_shop_day", "claim_shop_day")  # one in each DAG
SECRET_SETTINGS = ("PASSWORD", "PASSPHRASE", "API_KEY", "SECRET", "TOKEN", "SALT", "WEBHOOK")
DBT_RESULTS_DIR = Path("/tmp/dbt-run-results")
TRIAGE = ["/opt/pipeline-venv/bin/python", "-m", "agents.triage.triage"]
TRIAGE_TIMEOUT_S = 120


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


def results_file(ti) -> Path:
    name = "__".join([ti.dag_id, ti.run_id, ti.task_id, str(ti.try_number)])
    return DBT_RESULTS_DIR / (re.sub(r"[^A-Za-z0-9._-]", "-", name) + ".json")


def keep_run_results(project_dir: str, context: dict) -> None:
    """Cosmos callback, after every dbt command: save the failures from run_results.json.

    Cosmos runs dbt in a temporary folder and deletes it, so this is the only chance. The SQL is
    left out: that of int_partner_deliveries contains the partner salt.
    """
    source = Path(project_dir) / "target" / "run_results.json"
    if not source.is_file():
        return
    keep = ("unique_id", "status", "failures", "message")
    results = [
        {key: result.get(key) for key in keep}
        for result in json.loads(source.read_text())["results"]
        if result["status"] not in ("success", "pass", "skipped")
    ]
    if results:
        DBT_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        text = mask_secrets(json.dumps({"results": results}))
        results_file(context["ti"]).write_text(text)


def dbt_results(ti) -> dict | None:
    path = results_file(ti)
    return json.loads(path.read_text()) if path.is_file() else None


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
        "dbt_run_results": dbt_results(ti),
    }


def record_failure(context: dict) -> None:
    report = build_report(context)
    parts = [report["failed_at"][:19], report["dag_id"], report["task_id"]]
    name = re.sub(r"[^A-Za-z0-9._-]", "-", "__".join(parts))
    path = FAILURES_DIR / f"{name}.json"
    path.write_text(json.dumps(report, indent=2))
    print(f"Failure report: {path}")
    start_triage(path)


def start_triage(report: Path) -> None:
    """Explain the failure and alert. Problems here are printed, never raised."""
    try:
        done = subprocess.run(
            [*TRIAGE, str(report)],
            cwd="/opt/pipeline",
            env={**os.environ, "PYTHONPATH": "/opt/pipeline"},
            capture_output=True,
            text=True,
            timeout=TRIAGE_TIMEOUT_S,
        )
        print(mask_secrets(f"Triage (exit code {done.returncode}):\n{done.stdout}{done.stderr}"))
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"Triage did not run: {type(error).__name__}")
