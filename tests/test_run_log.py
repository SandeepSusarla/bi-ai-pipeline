"""Tests for the run log and the dlt settings. Nothing here connects to Snowflake."""

import json

import dlt
import pytest

from ingestion import config
from ingestion.run_log import run_pipeline
from tests.fakes import FakeSnowflake


def test_success_is_logged_with_rows_per_table(warehouse):
    log = FakeSnowflake()
    numbers = dlt.resource([{"n": 1}, {"n": 2}], name="numbers")
    run_pipeline(log, warehouse.pipeline("demo"), numbers, ["numbers", "empty"])

    (start, started), (finish, finished) = log.calls
    assert (start, finish) == ("INSERT", "UPDATE")
    status, rows, error, run_id = finished
    assert (status, error) == ("SUCCEEDED", None)
    assert json.loads(rows) == {"numbers": 2, "empty": 0}
    assert started == (run_id, "demo")


def test_failure_is_logged_and_still_raised(warehouse):
    @dlt.resource
    def broken():
        raise ConnectionError("source is down")
        yield

    log = FakeSnowflake()
    with pytest.raises(Exception, match="source is down"):
        run_pipeline(log, warehouse.pipeline("demo"), broken(), ["broken"])
    status, rows, error, _run_id = log.calls[-1][1]
    assert (status, rows) == ("FAILED", None)
    assert "source is down" in error


def test_dlt_uses_the_phase_2_settings(monkeypatch):
    settings = {
        "ACCOUNT": "org-acct",
        "USER": "PIPELINE_SVC",
        "ROLE": "LOADER",
        "WAREHOUSE": "TRANSFORM_WH",
        "PRIVATE_KEY_PATH": "/keys/test.p8",
        "PRIVATE_KEY_PASSPHRASE": "",
    }
    for name, value in settings.items():
        monkeypatch.setenv(f"SNOWFLAKE_{name}", value)
    params = config.dlt_snowflake().config_params
    credentials = params["credentials"]
    assert credentials["database"] == "RAW"
    assert (credentials["host"], credentials["role"]) == ("org-acct", "LOADER")
    assert credentials["private_key_path"] == "/keys/test.p8"
    assert params["staging_dataset_name_layout"] == "shop_staging"
