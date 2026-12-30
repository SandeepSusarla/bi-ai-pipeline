"""What the agents know: the marts' column descriptions from dbt, and the metric definitions.

Both come from files the project already keeps, so the app, dbt and Power BI share one definition.
The text is identical in every call, which lets Claude's prompt cache reuse it at 10% of the price.
"""

import json
from functools import lru_cache

from apps.ask_data.guard import ALLOWED_TABLES, BLOCKED_COLUMNS, ID_COLUMNS
from apps.ask_data.settings import MANIFEST, METRICS


@lru_cache
def marts() -> dict[str, dict]:
    """{table: {"description": ..., "columns": {column: description}}} from the dbt manifest."""
    if not MANIFEST.is_file():
        raise RuntimeError("dbt/target/manifest.json is missing. Run: make dbt-parse")
    nodes = json.loads(MANIFEST.read_text())["nodes"].values()
    models = [n for n in nodes if n["resource_type"] == "model" and n["schema"] == "MARTS"]
    return {
        node["name"].upper(): {
            "description": " ".join(node["description"].split()),
            "columns": {
                c["name"].upper(): " ".join(c["description"].split())
                for c in node["columns"].values()
            },
        }
        for node in sorted(models, key=lambda n: n["name"])
        if node["name"].upper() in ALLOWED_TABLES
    }


def schema() -> dict[str, dict[str, str]]:
    """The same, in the shape the guard needs. It checks names only, so every type is VARCHAR."""
    return {t: {c: "VARCHAR" for c in mart["columns"]} for t, mart in marts().items()}


@lru_cache
def tables_text() -> str:
    lines = []
    for table, mart in marts().items():
        lines.append(f"\n### ANALYTICS.MARTS.{table}\n{mart['description']}")
        for column, description in mart["columns"].items():
            if column in BLOCKED_COLUMNS:
                continue
            mark = " [ID: join, group and COUNT(DISTINCT) only]" if column in ID_COLUMNS else ""
            lines.append(f"- {column}{mark}: {description}")
    return "\n".join(lines)


@lru_cache
def metrics_text() -> str:
    return METRICS.read_text()


@lru_cache
def grounding() -> str:
    return (
        "<tables>\n"
        + tables_text()
        + "\n</tables>\n\n<metric_definitions>\nThe Power BI report uses these definitions, so "
        "use exactly the same. The DAX shows the filters; write the same thing in SQL.\n\n"
        + metrics_text()
        + "\n</metric_definitions>"
    )
