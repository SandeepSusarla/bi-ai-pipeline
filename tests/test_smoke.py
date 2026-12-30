"""Smoke tests: prove the scaffold is intact and CI can run pytest."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_DIRS = [
    "ingestion",
    "infra/snowflake",
    "infra/aws",
    "dbt",
    "airflow",
    "apps/ask_data",
    "agents/triage",
    "mcp_server",
    "powerbi",
    "docs/decisions",
    "tests",
    ".github/workflows",
]

EXPECTED_DOCS = [
    "architecture.md",
    "runbook.md",
    "data-contract.md",
    "learning-log.md",
]


def test_python_version() -> None:
    assert sys.version_info[:2] >= (3, 12)


@pytest.mark.parametrize("folder", EXPECTED_DIRS)
def test_folder_exists(folder: str) -> None:
    assert (ROOT / folder).is_dir(), f"missing folder: {folder}"


@pytest.mark.parametrize("doc", EXPECTED_DOCS)
def test_doc_exists(doc: str) -> None:
    assert (ROOT / "docs" / doc).is_file(), f"missing doc: docs/{doc}"


def test_env_example_has_no_real_secrets() -> None:
    """Every value in .env.example must be empty or an obvious placeholder."""
    allowed = {"", "change_me", "olist", "5432", "TRANSFORM_WH", "us-east-2"}
    allowed |= {"PIPELINE_SVC", "ASKDATA_SVC", "LOADER", "default"}
    for line in (ROOT / ".env.example").read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        assert value in allowed, f"{key} in .env.example looks like a real value"
