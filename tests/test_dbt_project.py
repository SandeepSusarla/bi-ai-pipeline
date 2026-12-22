"""Checks the dbt project's conventions from its manifest, without Snowflake.

`dbt parse` reads every model, test and YAML file and writes target/manifest.json: a JSON
description of the whole project. These tests read it to enforce what CLAUDE.md asks for:
prefixes, a description on every model and column, and tests on every model.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

DBT_DIR = Path(__file__).resolve().parent.parent / "dbt"
PREFIXES = ("stg_", "int_", "fct_", "dim_")
# Dummy profile values: parse never connects.
OFFLINE_ENV = {
    "SNOWFLAKE_ACCOUNT": "offline",
    "SNOWFLAKE_USER": "offline",
    "SNOWFLAKE_WAREHOUSE": "offline",
    "SNOWFLAKE_PRIVATE_KEY_PATH": "/dev/null",
    "PARTNER_HASH_SALT": "offline-dummy-salt-never-used-for-real-keys",
    "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
}


def run_dbt(*args: str, target: Path) -> None:
    subprocess.run(
        ["dbt", *args, "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)],
        check=True,
        capture_output=True,
        env={**os.environ, **OFFLINE_ENV, "DBT_TARGET_PATH": str(target)},
    )


@pytest.fixture(scope="module")
def manifest(tmp_path_factory) -> dict:
    target = tmp_path_factory.mktemp("dbt_target")
    if not (DBT_DIR / "dbt_packages" / "dbt_utils").exists():
        run_dbt("deps", target=target)  # downloads dbt_utils from hub.getdbt.com
    run_dbt("parse", "--no-partial-parse", target=target)
    return json.loads((target / "manifest.json").read_text())


def our_nodes(manifest: dict, resource_type: str) -> list[dict]:
    return [
        n
        for n in manifest["nodes"].values()
        if n["resource_type"] == resource_type and n["package_name"] == "bi_ai_pipeline"
    ]


def test_models_use_the_layer_prefixes(manifest):
    bad = [m["name"] for m in our_nodes(manifest, "model") if not m["name"].startswith(PREFIXES)]
    assert bad == []


def test_every_model_and_snapshot_has_a_description(manifest):
    nodes = our_nodes(manifest, "model") + our_nodes(manifest, "snapshot")
    assert [n["name"] for n in nodes if not n["description"].strip()] == []


def test_every_documented_column_has_a_description(manifest):
    nodes = our_nodes(manifest, "model") + our_nodes(manifest, "snapshot")
    missing = [
        f"{n['name']}.{c['name']}"
        for n in nodes
        for c in n["columns"].values()
        if not c["description"].strip()
    ]
    assert missing == []


def test_every_model_documents_its_columns(manifest):
    assert [m["name"] for m in our_nodes(manifest, "model") if not m["columns"]] == []


def test_every_model_has_a_data_test(manifest):
    tested = {
        dep
        for t in our_nodes(manifest, "test")
        for dep in t["depends_on"]["nodes"]
        if dep.startswith("model.")
    }
    untested = [m["name"] for m in our_nodes(manifest, "model") if m["unique_id"] not in tested]
    assert untested == []


def test_every_source_table_has_a_description(manifest):
    missing = [s["name"] for s in manifest["sources"].values() if not s["description"].strip()]
    assert missing == []


def test_shared_views_are_secure_and_protected(manifest):
    """Everything dbt builds in SHARE needs these settings, or a rebuild would drop a protection."""
    shared = [m for m in our_nodes(manifest, "model") if m["database"] == "SHARE"]
    assert {m["name"] for m in shared} == {"fct_partner_delivery_monthly", "fct_partner_deliveries"}
    for model in shared:
        config = model["config"]
        assert config["materialized"] == "view" and config["secure"] and config["copy_grants"]
        assert "PARTNER_STATE_POLICY" in config["row_access_policy"], model["name"]
        assert config["contract"]["enforced"], model["name"]


def test_shared_views_have_no_identifying_columns(manifest):
    forbidden = ("order_id", "customer_id", "unique_id", "_sk", "zip", "city", "latitude")
    forbidden += ("longitude", "review", "seller", "_at", "purchase_date")
    columns = {
        c for m in our_nodes(manifest, "model") if m["database"] == "SHARE" for c in m["columns"]
    }
    assert [c for c in columns if any(word in c for word in forbidden)] == []


def test_delivery_key_is_masked_and_the_salt_is_not_in_the_manifest(manifest):
    view = manifest["nodes"]["model.bi_ai_pipeline.fct_partner_deliveries"]
    meta = view["columns"]["delivery_key"]["config"]["meta"]
    assert meta["masking_policy"] == "SHARE.GOVERNANCE.DELIVERY_KEY_MASK"
    assert OFFLINE_ENV["PARTNER_HASH_SALT"] not in json.dumps(manifest)


def test_marts_are_exposed(manifest):
    exposed = {d for e in manifest["exposures"].values() for d in e["depends_on"]["nodes"]}
    marts = [m for m in our_nodes(manifest, "model") if m["name"].startswith(("fct_", "dim_"))]
    assert [m["name"] for m in marts if m["unique_id"] not in exposed] == []
