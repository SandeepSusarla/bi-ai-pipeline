# 0001: Python tooling: uv, ruff, pytest, pre-commit with gitleaks

- **Status:** accepted
- **Date:** 2026-12-17

## Context
The project mixes Python (dlt, Airflow, Streamlit, agents) and SQL (Snowflake, dbt).
It must build identically from a clean clone, in CI, and later in the Airflow image,
and it will hold credentials for Snowflake, AWS and Anthropic.

## Decision
- **uv** for Python versions, virtualenvs and a lockfile (`uv.lock`).
- **ruff** for linting and formatting Python; **sqlfluff** (Snowflake dialect) for SQL.
- **pytest** for tests.
- **pre-commit** runs ruff, sqlfluff and **gitleaks** before every commit; CI re-runs ruff and pytest on every push.
- **make** gives one short command per task.

## Alternatives considered
- pip + requirements.txt: no real lockfile for transitive deps, slower, needs a separate venv tool.
- Poetry: works, but slower and does not manage Python versions.
- black + flake8 + isort: three tools where ruff is one.
- detect-secrets: needs a baseline file to manage; gitleaks works with zero config and is widely used.

## Consequences
- Every contributor must run `make install` once so the hooks are active.
- CI uses `uv sync --locked`: changing dependencies requires committing the updated `uv.lock`.
- sqlfluff uses the jinja templater until the dbt project exists; switch to the dbt templater then.
