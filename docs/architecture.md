# Architecture

## Overview
<!-- One paragraph: what the platform does and for whom. -->

## Diagram
See the Mermaid diagram in the [README](../README.md#architecture).

## Components
| Layer | Technology | Purpose | Phase |
|-------|------------|---------|-------|
| Sources | Olist CSV, PostgreSQL 16 (`shop`, replayed daily), Frankfurter API | Simulate a live shop, a daily file feed and a reference-rate API | 1 |
| Landing | S3 raw zone | | |
| Load | COPY INTO, dlt | | |
| Warehouse | Snowflake RAW / ANALYTICS / SHARE | | |
| Transform | dbt Core | | |
| Orchestration | Airflow (Astro) + Cosmos | | |
| Consumption | Power BI, Streamlit + Claude | | |
| Operations | Triage agent | | |

## Snowflake layout
| Database | Schemas | Owner role | Readers |
|----------|---------|------------|---------|
| RAW | | LOADER | |
| ANALYTICS | STAGING, INTERMEDIATE, MARTS | TRANSFORMER | REPORTER |
| SHARE | | | PARTNER_READER |

## Data flow
<!-- Step-by-step path of one record from source to dashboard. -->

## Security
<!-- Roles, key-pair auth, secrets handling, de-identification. -->

## Cost controls
<!-- XSMALL warehouse, 60 s auto-suspend, resource monitor. -->
