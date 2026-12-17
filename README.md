# bi-ai-pipeline

End-to-end BI data platform built with AI: Olist e-commerce data flows from files,
PostgreSQL and an exchange-rate API into Snowflake, is modelled with dbt,
orchestrated by Airflow, reported in Power BI and queried in plain English with Claude.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        CSV[Olist CSV files]
        PG[(PostgreSQL 16<br/>Olist orders<br/>Docker)]
        FX[Frankfurter<br/>exchange-rate API]
    end

    subgraph AWS
        S3[(S3 raw zone)]
    end

    subgraph Snowflake
        STAGE[External stage]
        RAW[(RAW)]
        subgraph ANALYTICS
            STG[STAGING] --> INT[INTERMEDIATE] --> MARTS[MARTS]
        end
        SHARE[(SHARE<br/>de-identified<br/>partner product)]
    end

    CSV --> S3 --> STAGE -->|COPY INTO| RAW
    PG -->|dlt| RAW
    FX -->|dlt| RAW
    RAW -->|dbt| STG
    MARTS --> SHARE
    MARTS --> PBI[Power BI]
    MARTS --> APP[Streamlit Ask-Data<br/>+ Claude]

    AF{{Airflow + Cosmos}} -.orchestrates.-> S3
    AF -.-> RAW
    AF -.-> STG
    AF -.failures.-> TRIAGE[Triage agent<br/>+ Claude]
```

See [docs/architecture.md](docs/architecture.md) for details.

## Quick start (clean clone)

Prerequisites: [uv](https://docs.astral.sh/uv/), Docker with Compose, make, git.

```bash
git clone https://github.com/SandeepSusarla/bi-ai-pipeline.git
cd bi-ai-pipeline
cp .env.example .env          # then edit POSTGRES_PASSWORD
make install                  # uv sync + pre-commit hooks
make lint                     # ruff, sqlfluff, gitleaks
make test                     # pytest
make up                       # start PostgreSQL 16
make down                     # stop it (data kept in the pgdata volume)
```

## Make targets

| Command        | What it does                                          |
|----------------|-------------------------------------------------------|
| `make install` | Install locked Python deps and git hooks              |
| `make up`      | Start PostgreSQL and wait until healthy               |
| `make down`    | Stop containers; the `pgdata` volume keeps the data   |
| `make test`    | Run pytest                                            |
| `make lint`    | Run every pre-commit hook against every file          |

## Repository layout

| Folder              | Purpose                                         |
|---------------------|-------------------------------------------------|
| `ingestion/`        | dlt pipelines (Postgres, Frankfurter API)       |
| `infra/snowflake/`  | Databases, roles, warehouses, stages (SQL)      |
| `infra/aws/`        | S3 bucket, IAM role for the storage integration |
| `dbt/`              | dbt project: staging, intermediate, marts       |
| `airflow/`          | Astro project, DAGs, Cosmos                     |
| `apps/ask_data/`    | Streamlit app answering questions with Claude   |
| `agents/triage/`    | Agent that explains pipeline failures           |
| `powerbi/`          | Power BI report files                           |
| `docs/`             | Architecture, runbook, data contract, decisions |
| `tests/`            | pytest suite                                    |

## Phases

- [x] Phase 0: project scaffold
- [ ] Phase 1: Snowflake account setup
- [ ] Phase 2: files to S3 to Snowflake RAW
- [ ] Phase 3: Postgres and API ingestion with dlt
- [ ] Phase 4: dbt models and tests
- [ ] Phase 5: Airflow orchestration
- [ ] Phase 6: SHARE partner product
- [ ] Phase 7: Power BI
- [ ] Phase 8: Ask-Data Streamlit app
- [ ] Phase 9: Triage agent

## Docs

[Architecture](docs/architecture.md) ·
[Runbook](docs/runbook.md) ·
[Data contract](docs/data-contract.md) ·
[Learning log](docs/learning-log.md) ·
[Decisions](docs/decisions/)
