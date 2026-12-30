# Architecture

## Overview
<!-- One paragraph: what the platform does and for whom. -->

## Diagram
See the Mermaid diagram in the [README](../README.md#architecture).

## Components
| Layer | Technology | Purpose | Phase |
|-------|------------|---------|-------|
| Sources | Olist CSV, PostgreSQL 16 (`shop`, replayed daily), Frankfurter API | Simulate a live shop, a daily file feed and a reference-rate API | 1 |
| Landing | S3 raw zone (`raw/olist/<table>/`), Terraform | Keep files as they arrived, versioned | 2 |
| Load (files) | COPY INTO (`ingestion/load_raw.py`) | Load new files once, audit each one | 2 |
| Load (Postgres, API) | dlt (`ingestion/load_shop.py`, `ingestion/load_fx.py`) | Merge changed rows and new dates, log each run | 3 |
| Warehouse | Snowflake RAW / ANALYTICS / SHARE | Storage and compute, one role per job | 2 |
| Transform | dbt Core 1.12 + dbt-snowflake (`dbt/`) | Staging, SCD2 snapshot, star schema with incremental facts, tests and docs | 4 |
| Orchestration | Airflow 3 on Astro Runtime + Cosmos (`airflow/`) | Replay a shop day, then load, build, test and check it; one task per dbt model | 5 |
| Partner product | Secure views, row access and masking policies, data share (`dbt/models/partner/`, `infra/snowflake/10` to `13`) | De-identified delivery performance for a partner | 6 |
| Reporting | Power BI, Import mode (`powerbi/`) | Three pages on a star schema with 16 documented measures | 7 |
| Ask-Data app | Streamlit, Claude, sqlglot (`apps/ask_data/`); also an MCP server (`mcp_server/`) | Reviewed answers in plain English, with their SQL ([0009](decisions/0009-ai-layer.md)) | 8 |
| Operations | Claude and Slack (`agents/triage/`, `apps/digest/`) | Explain a failed task; say what changed each day | 8 |

## Snowflake layout
| Database | Schemas | Owner role | Readers |
|----------|---------|------------|---------|
| RAW | OLIST_FILES, SHOP, FX, SHOP_STAGING (dlt's merge batches), AUDIT | LOADER | TRANSFORMER |
| ANALYTICS | STAGING, INTERMEDIATE, MARTS, SNAPSHOTS (history, not rebuildable) | TRANSFORMER | REPORTER (MARTS only) |
| SHARE | PARTNER | TRANSFORMER | PARTNER_READER, and consumer accounts through `PARTNER_DELIVERY_SHARE` |
| SHARE | GOVERNANCE (entitlements and policies) | SYSADMIN | nobody; TRANSFORMER may attach the policies |

## Data flow
One order item, from source to dashboard:
1. `make replay` inserts it into Postgres `shop.order_items`; later replays change its order's status.
2. dlt merges it into `RAW.SHOP.ORDER_ITEMS` (cursor on `updated_at`).
3. dbt: `STAGING.stg_shop__order_items` renames it (view), `MARTS.fct_order_items` MERGEs it with its order's
   status, the customer version at purchase (`customer_sk`, via `int_customer_id_map` and `dim_customers`) and
   the BRL→USD rate of the purchase day (`int_fx_rates_daily`, forward-filled with ASOF JOIN).
4. Tests check its key, its relationships to the dimensions and its amounts before anything downstream runs.
5. Power BI and the ask-data app read `MARTS` as REPORTER.

## dbt layers
| Layer | Schema | Materialization | Models |
|-------|--------|-----------------|--------|
| Staging | STAGING | view | `stg_shop__*`, `stg_olist__*`, `stg_fx__daily_rates`: names, types, latest load per key |
| Intermediate | INTERMEDIATE | view | `int_customer_id_map`, `int_customers__current_address`, `int_fx_rates_daily`, `int_order_reviews__latest` |
| Snapshot | SNAPSHOTS | snapshot (non-transient) | `snap_customers`: SCD2 address history |
| Marts | MARTS | table / incremental | `dim_customers` (SCD2), `dim_products`, `dim_sellers`, `dim_date`, `fct_order_items`, `fct_orders`, `fct_payments` |
| Partner | INTERMEDIATE, then SHARE.PARTNER | table, then secure views | `int_partner_deliveries` (private), `fct_partner_delivery_monthly`, `fct_partner_deliveries` |

Patterns and their compiled SQL: [dbt-patterns.md](dbt-patterns.md). Why: [decision 0005](decisions/0005-dbt-modeling.md).

## Orchestration
| DAG | Starts | Tasks |
|-----|--------|-------|
| `simulate_shop_day` | daily | claim the next shop day → replay it into Postgres → emit the `shop_day` Asset |
| `daily_pipeline` | on `shop_day` | wait for the review file → `load_shop`, `load_fx`, `upload_s3` in parallel → `load_raw` → dbt (Cosmos) → `qa` → source freshness → mark the day complete |

One day at a time: `simulate_shop_day` is skipped until `daily_pipeline` has marked the previous day complete in
`shop.day_runs`. Why: [decision 0006](decisions/0006-airflow-orchestration.md).

## Security
- **Snowflake sign-in:** `PIPELINE_SVC` is a service user with a key pair and no password. It holds
  LOADER and TRANSFORMER, one at a time.
- **Snowflake to S3:** no stored key. Snowflake assumes the IAM role `bi-pipeline-snowflake-s3-read`.
  The role's trust policy names our Snowflake account's IAM user and requires our external ID; its
  permission policy allows only reading `raw/`.
- **Power BI:** signs in as `POWERBI_SVC`, a service user with its own key pair and only REPORTER. The key stays in the Windows
  profile. `make pbi-sync` leaves the data out of Git and replaces the account address. Why: [decision 0008](decisions/0008-power-bi.md).
- **S3:** all public access is blocked, and versioning keeps overwritten files for 30 days.
- **dlt:** gets the same key pair settings in memory from `ingestion/config.py`. Its Postgres session is
  read-only, and its usage telemetry is off.
- **dbt:** `dbt/profiles.yml` holds only `env_var()` lookups; make passes `.env` with `uv run --env-file`.
  It always builds as TRANSFORMER, which reads RAW and owns the ANALYTICS schemas.
- **Airflow:** `~/.snowflake` and `~/.aws` are mounted read-only into the containers, which run as the user's own id.
  Settings come from `.env`. No key is copied into the image. The UI listens on localhost only and has no login.
- **Secrets:** `.env` and `terraform.tfvars` are gitignored, and gitleaks checks every commit.

- **Partner product:** a reader sees only the states listed for its account in `SHARE.GOVERNANCE.PARTNER_ENTITLEMENTS` (row
  access policy), and `delivery_key` only if entitled (masking policy). Groups under 10 orders or 10 people are left out.
  The key's salt is in `.env`; it also appears in Snowflake's query history and in `dbt/target/`, but not in Airflow
  (`should_store_compiled_sql=False`). Why: [decision 0007](decisions/0007-partner-data-privacy.md).

## Cost controls
- One XSMALL warehouse (1 credit per running hour) that suspends after 60 idle seconds.
- An account resource monitor with 30 credits a month: notify at 50%, suspend at 90%. It covers
  warehouses only, not serverless features.
- Lifecycle rules delete old S3 file versions after 30 days.
- dbt: views for staging and intermediate, transient tables for marts, incremental MERGEs for the facts
  (a daily run reads 3 days, not the whole history). A full build takes about 30 seconds on XSMALL.
