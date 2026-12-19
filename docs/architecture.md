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
| Transform | dbt Core | | |
| Orchestration | Airflow (Astro) + Cosmos | | |
| Consumption | Power BI, Streamlit + Claude | | |
| Operations | Triage agent | | |

## Snowflake layout
| Database | Schemas | Owner role | Readers |
|----------|---------|------------|---------|
| RAW | OLIST_FILES, SHOP, FX, SHOP_STAGING (dlt's merge batches), AUDIT | LOADER | TRANSFORMER |
| ANALYTICS | STAGING, INTERMEDIATE, MARTS | TRANSFORMER | REPORTER (MARTS only) |
| SHARE | PARTNER | TRANSFORMER | PARTNER_READER |

## Data flow
<!-- Step-by-step path of one record from source to dashboard. -->

## Security
- **Snowflake sign-in:** `PIPELINE_SVC` is a service user with a key pair and no password. It holds
  LOADER and TRANSFORMER, one at a time.
- **Snowflake to S3:** no stored key. Snowflake assumes the IAM role `bi-pipeline-snowflake-s3-read`.
  The role's trust policy names our Snowflake account's IAM user and requires our external ID; its
  permission policy allows only reading `raw/`.
- **S3:** all public access is blocked, and versioning keeps overwritten files for 30 days.
- **dlt:** gets the same key pair settings in memory from `ingestion/config.py`. Its Postgres session is
  read-only, and its usage telemetry is off.
- **Secrets:** `.env` and `terraform.tfvars` are gitignored, and gitleaks checks every commit.

<!-- Phase 6: de-identification. -->

## Cost controls
- One XSMALL warehouse (1 credit per running hour) that suspends after 60 idle seconds.
- An account resource monitor with 30 credits a month: notify at 50%, suspend at 90%. It covers
  warehouses only, not serverless features.
- Lifecycle rules delete old S3 file versions after 30 days.
