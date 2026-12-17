# BI AI Pipeline: context for Claude Code

## About me
I'm Sandeep, a data engineer with 6+ years in SQL, Oracle PL/SQL, Snowflake,
Informatica PowerCenter and SAP Data Services. I'm new to dbt, Airflow, dlt and
Python project tooling. I'm building this project to prove I can build an
end-to-end data platform with AI, and I will be interviewed on every part of it.

## How we work
- One phase per session. Start every phase in plan mode. Show me the plan, the
  files you'll create, the commands you'll run, and anything I must do by hand
  (accounts, keys, clicks in a UI). Wait for my approval before changing files.
- Teach as you build. When you introduce a concept (a dbt incremental model, an
  Airflow sensor, a Snowflake storage integration), explain it in 2-3 sentences
  for an experienced SQL engineer and link the official docs.
- Compare to what I know. Where a pattern matches Informatica, PL/SQL or Snowflake
  MERGE work I've done, say so.
- When something fails, show me the error and your diagnosis before fixing it.
- Small commits with clear messages. Never commit secrets: use .env and keep
  .env.example up to date.
- Never run anything that costs money without asking first: no warehouse larger
  than XSMALL, no MWAA, no EC2, no paid API calls in loops.
- Prefer simple, readable code over clever code. I must be able to explain it.

## Architecture
Sources: Olist CSV files, a PostgreSQL copy of Olist orders (Docker), and the
Frankfurter exchange-rate API.
Flow: files -> S3 (raw zone) -> Snowflake external stage -> COPY INTO RAW;
Postgres and API -> dlt -> Snowflake RAW; dbt builds STAGING -> INTERMEDIATE ->
MARTS in ANALYTICS; a de-identified partner product in SHARE; Airflow
orchestrates everything; Power BI reads the marts; a Streamlit app answers
questions with Claude; a triage agent explains failures.

## Conventions
- Python 3.12, uv, ruff, pytest.
- Snowflake (AWS us-east-2, Enterprise edition): databases RAW, ANALYTICS, SHARE;
  warehouse TRANSFORM_WH (XSMALL, auto-suspend 60 s); roles LOADER, TRANSFORMER,
  REPORTER, PARTNER_READER; a resource monitor on the account.
- dbt Core with dbt-snowflake. Model prefixes stg_, int_, fct_, dim_. Every model
  has a description and tests. SQL is linted with sqlfluff.
- Airflow through the Astro CLI, with Astronomer Cosmos to run dbt.
- Folders: ingestion/, infra/snowflake/, infra/aws/, dbt/, airflow/,
  apps/ask_data/, agents/triage/, powerbi/, docs/, tests/, .github/workflows/.
- docs/ holds architecture.md, runbook.md, data-contract.md, learning-log.md and
  decisions/ (one short decision record per major choice).

## Definition of done for every phase
1. It runs from a clean clone using commands written in the README.
2. Tests pass.
3. README, runbook and a decision record are updated.
4. You give me 5 interview questions about this phase with the answers I should
   be able to give.
5. Everything is committed and pushed.
