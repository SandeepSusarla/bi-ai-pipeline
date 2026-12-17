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

Prerequisites: [uv](https://docs.astral.sh/uv/), Docker with Compose, make, git, and the
[Olist dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (free Kaggle login):
unzip its 9 CSV files into `data/olist/` (gitignored).

```bash
git clone https://github.com/SandeepSusarla/bi-ai-pipeline.git
cd bi-ai-pipeline
cp .env.example .env          # then edit POSTGRES_PASSWORD
make install                  # uv sync + pre-commit hooks
make lint                     # ruff, sqlfluff, gitleaks
make test                     # pytest
make up                       # start PostgreSQL 16
make load-pg                  # load orders placed before 2018-01-01 into schema shop
make replay DATE=2018-01-01 TO=2018-01-07   # release a week of orders, updates, reviews
make profile                  # profile every source -> docs/data-profile.md
make down                     # stop it (data kept in the pgdata volume)
```

## Sources (Phase 1)

| Source | Where it lives | How it changes |
|--------|----------------|----------------|
| Orders, order items, payments, customers | PostgreSQL schema `shop` | `make replay` releases one day at a time: new orders, status changes, customer moves |
| Reviews | `landing/reviews/<date>.csv` | one file per replayed day |
| Products, sellers, geolocation, category translation | `data/olist/*.csv` | static; uploaded to S3 in Phase 2 |
| BRL → USD rates | Frankfurter API (`ingestion/frankfurter.py`) | one rate per business day |

Why a replay: [decision 0002](docs/decisions/0002-replay-simulated-oltp.md). Profile: [data-profile.md](docs/data-profile.md).

## Make targets

| Command        | What it does                                          |
|----------------|-------------------------------------------------------|
| `make install` | Install locked Python deps and git hooks              |
| `make up`      | Start PostgreSQL and wait until healthy               |
| `make down`    | Stop containers; the `pgdata` volume keeps the data   |
| `make test`    | Run pytest                                            |
| `make lint`    | Run every pre-commit hook against every file          |
| `make load-pg` | Initial load of schema `shop` (`CUTOFF=` to change the date) |
| `make reset-pg`| Drop schema `shop` and reload it                      |
| `make replay DATE=… [TO=…]` | Replay one day or a range into `shop`    |
| `make fx START=… END=…` | Print BRL→USD rates from Frankfurter         |
| `make profile` | Write docs/data-profile.md                            |

## Repository layout

| Folder              | Purpose                                         |
|---------------------|-------------------------------------------------|
| `ingestion/`        | Source loader, daily replay, FX client, profiler; dlt pipelines later |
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
- [x] Phase 1: sources (Postgres `shop`, daily replay, FX client, profiling)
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
