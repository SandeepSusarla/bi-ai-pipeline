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
    MARTS -->|dbt| SHARE
    SHARE -->|data share| PARTNER[Logistics partner<br/>reader account]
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

## Cloud setup (once)

Also needs a Snowflake account, the AWS CLI with a profile that can manage S3 and the role
`bi-pipeline-snowflake-s3-read`, Terraform 1.10+, and an RSA key pair. Replace `<PLACEHOLDERS>` in
Snowsight, never in the repo files.

1. Fill in the Snowflake and AWS lines in `.env`.
2. In Snowsight, run `infra/snowflake/01` to `05` in order.
3. `cp infra/aws/terraform.tfvars.example infra/aws/terraform.tfvars` and fill in the two values
   that script 05 prints.
4. `make tf-plan`, read it, then `terraform -chdir=infra/aws apply`.
5. In Snowsight, run `06` (its `LIST` must not return an error), `07`, `08`, `09` and `10`.
6. Put a random secret in `.env` as `PARTNER_HASH_SALT` (`openssl rand -hex 32`).

Then load the files. All three commands are safe to re-run:

```bash
make review-history           # reviews from before the replay (make load-pg also writes them)
make upload-s3                # new and changed files -> s3://<bucket>/raw/olist/
make load-raw                 # COPY INTO RAW.OLIST_FILES + RAW.AUDIT.LOAD_AUDIT
```

Then load the shop tables and the exchange rates with dlt. Postgres must be running (`make up`):

```bash
make load-shop                # new and changed rows -> RAW.SHOP
make load-fx                  # new dates -> RAW.FX
make replay DATE=2018-01-08   # release the next day (one after your last replayed day)...
make load-shop                # ...and only that day's rows are loaded
```

Every dlt run is recorded in `RAW.AUDIT.PIPELINE_RUNS`. Check the results with
`infra/snowflake/99_verify.sql`.

Then build the models with dbt (as TRANSFORMER, into `ANALYTICS`):

```bash
make dbt-build                # staging -> snapshot -> marts, with every test (~30 s on XSMALL)
make dbt-freshness            # when was RAW last loaded?
make dbt-docs                 # docs site and lineage on http://localhost:8081
make qa                       # marts vs RAW: rows, money, people, missing keys
```

Or let Airflow do all of it. Prerequisite: the [Astro CLI](https://www.astronomer.io/docs/astro/cli/install-cli), and
`AIRFLOW_SNOWFLAKE_KEY_FILE` in `.env` (the key's file name in `~/.snowflake`):

```bash
make airflow-parse            # import the DAGs and run their tests in Docker (no cloud access)
make airflow-up               # build and start Airflow: http://localhost:8080, DAGs paused
```

Unpause both DAGs in the UI, then trigger `simulate_shop_day`. It replays the next shop day, and `daily_pipeline`
follows by itself. How to run it and what to do when a task fails: [runbook](docs/runbook.md#scheduled-jobs).

To share the partner product (`SHARE.PARTNER`), run these in Snowsight after `make dbt-build`: `11` (access tests, compare each
result with its comment), `12` (the share and a reader account), then `13` inside the reader account. What the partner gets:
[data contract](docs/data-contract.md#published-sharepartner-delivery-performance-for-the-logistics-partner).
Why: [decision 0007](docs/decisions/0007-partner-data-privacy.md).

To open the Power BI report (Windows, Power BI Desktop): run `infra/snowflake/14_powerbi_user.sql` in Snowsight with your public
key, open `powerbi/olist_sales.pbip`, set the parameter `SnowflakeServer` to your account, sign in with the key pair and refresh.
Steps: [build guide](powerbi/BUILD_GUIDE.md). Measures: [metrics](docs/metrics.md). Checks: [validation.sql](powerbi/validation.sql).

### Ask the data (AI layer)

Ask a question in plain English and get an answer whose every number comes from a query that just ran. A writer agent plans the
SQL, code checks it, a reviewer agent compares it with the question, Snowflake runs it, and both check the text before you see it.

```mermaid
flowchart LR
    Q[Question] --> W[Writer: plan SQL] --> G{{Guard<br/>code}} --> R1[Reviewer: SQL] --> SF[(MARTS<br/>as REPORTER)]
    SF --> D[Writer: draft] --> N{{Number and privacy<br/>check, code}} --> R2[Reviewer: answer] --> A[Answer + SQL<br/>+ table + chart]
    G -. refused .-> W
    R1 -. sent back .-> W
    N -. wrong number .-> D
    R2 -. sent back .-> D
```

Setup, once: make a key pair, run `infra/snowflake/15_ask_data_user.sql` in Snowsight with the public key, and fill in the AI block
of `.env` (Anthropic key, `ASK_SNOWFLAKE_*`, Slack webhook). Then:

```bash
make dbt-parse                # writes the manifest that the agents read
make ask                      # the app, on http://localhost:8501
make ask-eval                 # 25 questions against hand-written SQL (paid, stops at $1)
make airflow-up               # rebuild Airflow, so failures are explained and the digest is posted in Slack
```

Claude Desktop and Claude Code can ask the same questions through a local [MCP server](mcp_server/README.md).
Why it is built this way: [decision 0009](docs/decisions/0009-ai-layer.md).

### Power BI pages

| Executive overview | Delivery performance | Seller scorecard |
|---|---|---|
| ![Executive overview: revenue, orders and delivery headline numbers, monthly revenue, top categories and states](docs/images/powerbi-executive-overview.png) | ![Delivery performance: on-time rate by month and state, review score of on-time and late orders](docs/images/powerbi-delivery-performance.png) | ![Seller scorecard: on-time rate against order count, and a table of sellers](docs/images/powerbi-seller-scorecard.png) |

How the models work, with the SQL they compile to: [docs/dbt-patterns.md](docs/dbt-patterns.md).

## Sources

| Source | Where it lives | How it changes |
|--------|----------------|----------------|
| Orders, order items, payments, customers | PostgreSQL schema `shop` | `make replay` releases one day at a time: new orders, status changes, customer moves |
| Reviews | `landing/reviews/*.csv` → S3 | one history file, then one file per replayed day |
| Products, sellers, geolocation, category translation | `data/olist/*.csv` → S3 | static |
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
| `make review-history` | Write the reviews from before the replay to one file |
| `make upload-s3` | Upload new and changed files to the S3 raw zone     |
| `make load-raw` | COPY new files into Snowflake RAW and audit them     |
| `make load-shop` | Load new and changed shop rows into RAW.SHOP (`FULL=1` drops and reloads) |
| `make load-fx` | Load new BRL→USD rates into RAW.FX (`END=` to stop earlier) |
| `make tf-plan` | Show what Terraform would change in AWS               |
| `make dbt-build` | Build and test all dbt models (`SELECT=`, `FULL=1`)  |
| `make dbt-snapshot` | Record new customer address versions           |
| `make dbt-freshness` | Check when RAW was last loaded                 |
| `make dbt-docs` | Generate and serve the dbt docs site                |
| `make dbt-parse` / `make dbt-lint` | Check dbt without Snowflake (as CI does) |
| `make airflow-up` / `make airflow-down` | Build and start Airflow on http://localhost:8080 / stop it |
| `make airflow-parse` | Import every DAG and run the DAG tests in Docker |
| `make qa` | Check the marts against RAW in Snowflake (after `make dbt-build`) |
| `make ask` | Open the Ask-the-data app on http://localhost:8501 |
| `make ask-eval` | Ask the 25 evaluation questions (paid; `ONLY="q01 q07"`) |
| `make digest DATE=…` | Print the daily digest without posting it |
| `make triage` | Explain the newest failure report without posting it |
| `make mcp` | Run the MCP server by hand |
| `make pbi-sync` | Copy the Power BI project from Windows (`PBI_DIR=`) into `powerbi/`, without its data |

## Repository layout

| Folder              | Purpose                                         |
|---------------------|-------------------------------------------------|
| `ingestion/`        | Source loader, daily replay, FX client, profiler, S3 and COPY load, dlt pipelines |
| `infra/snowflake/`  | Databases, roles, warehouses, stages, partner policies and share (SQL) |
| `infra/aws/`        | S3 bucket, IAM role for the storage integration |
| `dbt/`              | dbt project: sources, staging, intermediate, snapshot, marts, partner views, tests, exposures |
| `airflow/`          | Astro project: image, two DAGs, failure reports, DAG tests |
| `apps/ask_data/`    | Streamlit app answering questions with Claude: guard, agents, evaluation |
| `apps/digest/`      | Daily "what changed" note for Slack |
| `mcp_server/`       | The same guarded questions as a tool for Claude Desktop and Claude Code |
| `agents/triage/`    | Agent that explains pipeline failures           |
| `powerbi/`          | Power BI project (model and pages as text), build guide, validation SQL |
| `docs/`             | Architecture, runbook, data contract, decisions |
| `tests/`            | pytest suite                                    |

## Phases

- [x] Phase 0: project scaffold
- [x] Phase 1: sources (Postgres `shop`, daily replay, FX client, profiling)
- [x] Phase 2: files to S3 to Snowflake RAW
- [x] Phase 3: Postgres and API ingestion with dlt
- [x] Phase 4: dbt models and tests
- [x] Phase 5: Airflow orchestration
- [x] Phase 6: SHARE partner product
- [x] Phase 7: Power BI
- [ ] Phase 8: Ask-Data Streamlit app
- [ ] Phase 9: Triage agent

## Docs

[Architecture](docs/architecture.md) ·
[Runbook](docs/runbook.md) ·
[Data contract](docs/data-contract.md) ·
[Learning log](docs/learning-log.md) ·
[Decisions](docs/decisions/) ·
[dbt patterns](docs/dbt-patterns.md)
