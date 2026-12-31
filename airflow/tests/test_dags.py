"""DAG structure tests. They run inside the Airflow image: make airflow-parse."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from airflow.models import DagBag

from include import failure_report

MODELS = [
    node["name"]
    for node in json.load(open("/opt/pipeline/dbt/target/manifest.json"))["nodes"].values()
    if node["resource_type"] in ("model", "snapshot")
]


@pytest.fixture(scope="module")
def dagbag():
    return DagBag("/usr/local/airflow/dags", include_examples=False)


@pytest.fixture(scope="module")
def simulate(dagbag):
    return dagbag.dags["simulate_shop_day"]


@pytest.fixture(scope="module")
def daily(dagbag):
    return dagbag.dags["daily_pipeline"]


def all_upstream(dag, task_id):
    return dag.get_task(task_id).get_flat_relative_ids(upstream=True)


def dbt_task(dag, name):
    """The task that builds a model or snapshot: dbt.<name>.run, dbt.<name>.snapshot, ..."""
    kinds = ("run", "snapshot")
    found = [
        t
        for t in dag.task_ids
        if t in [f"dbt.{name}.{k}" for k in kinds] + [f"dbt.{name}_{k}" for k in kinds]
    ]
    assert len(found) == 1, f"{name}: {found}"
    return found[0]


def test_every_dag_imports(dagbag):
    assert dagbag.import_errors == {}
    assert set(dagbag.dags) == {"simulate_shop_day", "daily_pipeline"}


@pytest.mark.parametrize("dag_id", ["simulate_shop_day", "daily_pipeline"])
def test_operating_rules(dagbag, dag_id):
    dag = dagbag.dags[dag_id]
    assert dag.catchup is False
    assert dag.max_active_runs == 1
    for task in dag.tasks:
        assert task.retries == (0 if task.task_id in ("qa", "daily_digest") else 2), task.task_id
        assert task.retry_delay == timedelta(minutes=2), task.task_id
        assert task.execution_timeout == timedelta(minutes=15), task.task_id
        assert task.has_on_failure_callback, task.task_id


def test_simulate_shop_day(simulate):
    assert simulate.schedule == "@daily"
    assert set(simulate.task_ids) == {"claim_shop_day", "replay_shop_day", "announce_shop_day"}
    assert all_upstream(simulate, "announce_shop_day") == {"claim_shop_day", "replay_shop_day"}
    assert [a.name for a in simulate.get_task("announce_shop_day").outlets] == ["shop_day"]


def test_daily_pipeline_is_triggered_by_the_asset(daily):
    assert [asset.name for asset in daily.schedule] == ["shop_day"]


def test_loads_run_in_parallel_between_sensor_and_load_raw(daily):
    loads = {"load_shop", "load_fx", "upload_s3"}
    assert daily.get_task("wait_for_reviews").upstream_task_ids == {"get_shop_day"}
    for load in loads:
        assert daily.get_task(load).upstream_task_ids == {"wait_for_reviews"}
    assert daily.get_task("load_raw").upstream_task_ids == loads


def test_every_model_has_a_task_after_load_raw(daily):
    for name in MODELS:
        assert "load_raw" in all_upstream(daily, dbt_task(daily, name)), name


def test_snapshot_runs_before_dim_customers(daily):
    upstream = all_upstream(daily, dbt_task(daily, "dim_customers"))
    assert dbt_task(daily, "snap_customers") in upstream


def test_partner_views_wait_for_the_marts_and_their_tests(daily):
    for view in ("fct_partner_delivery_monthly", "fct_partner_deliveries"):
        upstream = all_upstream(daily, dbt_task(daily, view))
        assert dbt_task(daily, "int_partner_deliveries") in upstream
        for mart in ("fct_orders", "fct_order_items", "dim_customers", "dim_products"):
            assert dbt_task(daily, mart) in upstream
            assert f"dbt.{mart}.test" in upstream, (view, mart)


def test_compiled_sql_is_not_stored(daily):
    """It would put the partner salt in Airflow's database and UI."""
    dbt_tasks = [t for t in daily.tasks if t.task_id.startswith("dbt.")]
    assert dbt_tasks
    assert [t.task_id for t in dbt_tasks if t.should_store_compiled_sql] == []


def test_qa_waits_for_every_dbt_task_then_freshness_then_complete(daily):
    dbt_tasks = {t for t in daily.task_ids if t.startswith("dbt.")}
    assert any(t.endswith("test") for t in dbt_tasks)
    assert dbt_tasks <= all_upstream(daily, "qa")
    assert daily.get_task("source_freshness").upstream_task_ids == {"qa"}
    assert daily.get_task("complete_shop_day").upstream_task_ids == {"source_freshness"}


def test_the_digest_is_last_so_it_cannot_block_the_next_day(daily):
    digest = daily.get_task("daily_digest")
    assert digest.upstream_task_ids == {"complete_shop_day"}
    assert digest.downstream_task_ids == set()


def test_failed_dbt_tests_are_kept_for_triage(tmp_path, monkeypatch, daily):
    monkeypatch.setattr(failure_report, "DBT_RESULTS_DIR", tmp_path / "kept")
    monkeypatch.setenv("PARTNER_HASH_SALT", "pepper-and-salt")
    target = tmp_path / "target"
    target.mkdir()
    passed = {"unique_id": "test.a", "status": "pass", "failures": 0, "message": None}
    failed = {
        "unique_id": "test.b",
        "status": "fail",
        "failures": 3,
        "message": "Got 3 results, pepper-and-salt",
        "compiled_code": "SELECT 'pepper-and-salt'",
    }
    (target / "run_results.json").write_text(json.dumps({"results": [passed, failed]}))
    ti = SimpleNamespace(dag_id="d", run_id="manual__1", task_id="dbt.x.test", try_number=1)

    failure_report.keep_run_results(str(tmp_path), {"ti": ti})

    kept = failure_report.dbt_results(ti)
    assert kept == {
        "results": [
            {
                "unique_id": "test.b",
                "status": "fail",
                "failures": 3,
                "message": "Got 3 results, ***",
            }
        ]
    }
    dbt_tasks = [t for t in daily.tasks if t.task_id.startswith("dbt.")]
    assert all(t.callback is failure_report.keep_run_results for t in dbt_tasks)


def test_a_broken_triage_never_hides_the_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(failure_report, "TRIAGE", ["/no/such/program"])
    failure_report.start_triage(tmp_path / "report.json")
    assert "Triage did not run" in capsys.readouterr().out


def test_failure_report_has_the_log_and_no_secrets(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(failure_report, "start_triage", started.append)
    monkeypatch.setattr(failure_report, "FAILURES_DIR", tmp_path / "failures")
    monkeypatch.setattr(failure_report, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setenv("POSTGRES_PASSWORD", "hunter22")
    monkeypatch.setenv("PARTNER_HASH_SALT", "pepper-and-salt")
    (tmp_path / "failures").mkdir()
    ti = SimpleNamespace(
        dag_id="d",
        run_id="manual__1",
        task_id="load_shop",
        try_number=3,
        xcom_pull=lambda task_ids: "2018-01-11" if task_ids == "get_shop_day" else None,
    )
    log = failure_report.log_file(ti)
    log.parent.mkdir(parents=True)
    log.write_text("connecting with hunter22 pepper-and-salt\nboom\n")

    failure_report.record_failure({"ti": ti, "exception": RuntimeError("bad: hunter22")})

    text = next((tmp_path / "failures").glob("*.json")).read_text()
    report = json.loads(text)
    assert "hunter22" not in text
    assert report["shop_day"] == "2018-01-11"
    assert report["error"] == "bad: ***"
    assert report["log_tail"] == ["connecting with *** ***", "boom"]
    assert (report["task_id"], report["attempt"]) == ("load_shop", 3)
    assert [path.name for path in started] == [p.name for p in (tmp_path / "failures").iterdir()]
