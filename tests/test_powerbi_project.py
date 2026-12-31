"""Checks the Power BI project's text files (TMDL) against the rules in decision 0008.

`make pbi-sync` copies the project into powerbi/. Until then the project tests are skipped.
TMDL docs: https://learn.microsoft.com/en-us/analysis-services/tmdl/tmdl-overview
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DEFINITION = REPO / "powerbi" / "olist_sales.SemanticModel" / "definition"
METRICS = REPO / "docs" / "metrics.md"

needs_project = pytest.mark.skipif(not DEFINITION.exists(), reason="run make pbi-sync first")


def parse_measures(tmdl: str) -> dict[str, dict[str, bool]]:
    """Each measure's name, and whether it has a description (///) and a display folder."""
    measures: dict[str, dict[str, bool]] = {}
    previous, current = "", None
    for line in tmdl.splitlines():
        text = line.strip()
        if match := re.match(r"measure (?:'((?:[^']|'')+)'|(\S+))\s*=", text):
            current = (match[1] or match[2]).replace("''", "'")
            measures[current] = {"description": previous.startswith("///"), "folder": False}
        elif re.match(r"(column|partition) ", text):
            current = None
        elif current and text.startswith("displayFolder:"):
            measures[current]["folder"] = True
        if text:
            previous = text
    return measures


def documented_measures() -> set[str]:
    return set(re.findall(r"^#### (.+)$", METRICS.read_text(), flags=re.MULTILINE))


def model_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8-sig") for p in sorted(DEFINITION.rglob("*.tmdl")))


def test_parse_measures():
    tmdl = """
table _Measures
\t/// Number of valid orders.
\tmeasure Orders = COUNTROWS ( fct_orders )
\t\tformatString: #,0
\t\tdisplayFolder: Sales

\tmeasure 'Revenue (USD)' =
\t\t\tSUM ( fct_order_items[PRICE_USD] )
\t\tlineageTag: abc

\tcolumn Column1
\t\tdisplayFolder: Other
"""
    assert parse_measures(tmdl) == {
        "Orders": {"description": True, "folder": True},
        "Revenue (USD)": {"description": False, "folder": False},
    }


def test_metrics_doc_has_dax_for_every_measure():
    text = METRICS.read_text()
    missing = [m for m in documented_measures() if f"```dax\n{m} =" not in text]
    assert documented_measures() and missing == []


@needs_project
def test_every_measure_is_described_and_in_a_folder():
    measures = parse_measures(model_text())
    assert [m for m, has in measures.items() if not (has["description"] and has["folder"])] == []


@needs_project
def test_measures_match_the_metrics_doc():
    assert set(parse_measures(model_text())) == documented_measures()


@needs_project
def test_import_mode_only():
    modes = set(re.findall(r"^\s*mode: (\w+)", model_text(), flags=re.MULTILINE))
    assert modes == {"import"}


@needs_project
def test_relationships_are_one_to_many_and_single_direction():
    text = (DEFINITION / "relationships.tmdl").read_text(encoding="utf-8-sig")
    assert len(re.findall(r"^relationship ", text, flags=re.MULTILINE)) == 8
    assert "bothDirections" not in text
    assert "toCardinality: many" not in text


@needs_project
def test_no_automatic_date_tables():
    assert "LocalDateTable" not in model_text()


@needs_project
def test_account_address_is_a_placeholder():
    project = [p for p in (REPO / "powerbi").glob("olist_sales.*/**/*") if p.is_file()]
    hosts = {
        host
        for p in project
        for host in re.findall(rb"([\w.<>-]+)\.snowflakecomputing\.com", p.read_bytes())
    }
    assert hosts <= {b"<account>"}
