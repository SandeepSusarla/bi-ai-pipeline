# 0004: Postgres and exchange rates reach RAW through dlt, typed and merged

- **Status:** accepted
- **Date:** 2026-12-19

## Context
The shop tables change in place: an order's status moves on, a customer moves city. RAW needs only the
changed rows each day, without duplicates. The exchange-rate API should be asked only for new dates. A
failed run must not lose rows, and every run must leave a record.

## Decision
- **dlt with a cursor on `updated_at`, merged on the primary key.** The composite keys are
  (order_id, order_item_id) and (order_id, payment_sequential). Rates are merged on (rate_date, base, quote).
- **RAW.SHOP and RAW.FX are typed; RAW.OLIST_FILES stays text.** A CSV has no types, so any type we give it
  is a guess that can reject a row, and dbt casts it later. Postgres has already enforced its types, so
  dlt copies them: `NUMERIC(10,2)` becomes `NUMBER(10,2)`, `TIMESTAMP` becomes `TIMESTAMP_NTZ`, and
  zip codes are text in both. Turning them into text would throw information away.
- **Snowflake holds the state that counts.** Each run deletes dlt's local working folder and restores
  the cursor from `_DLT_PIPELINE_STATE`. dlt only trusts state from loads marked complete in `_DLT_LOADS`.
- **One staging schema, `RAW.SHOP_STAGING`,** shared by both pipelines. It is created by script 08, because
  LOADER may not create schemas.
- **Our own run log, `RAW.AUDIT.PIPELINE_RUNS`.** `_DLT_LOADS` lists only loads that finished. Our row is
  written before the load starts, so failed and killed runs are visible too.
- **Credentials are passed in memory** from `ingestion/config.py`. There is no `.dlt/secrets.toml`, and
  dlt's usage telemetry is off.

## Alternatives considered
- **Load everything as text, like the files:** one rule for all of RAW, but dbt would have to rebuild types
  that Postgres already guarantees.
- **Append instead of merge:** keeps every version, but each consumer must then pick the latest row.
- **Full reload every day:** simple, and it would catch deletes, but it rereads everything.
- **Own Python with a MERGE statement:** no new tool, but we would write the state, staging, typing and
  schema changes ourselves.
- **Stage in `RAW.AUDIT`:** needs no new schema, but mixes batch copies with audit tables.
- **Trust dlt's local state:** after a failed load the next run finishes the leftovers and exits without
  reading new data, and an Airflow worker may not have the folder at all.

## Consequences
- RAW.SHOP holds only the latest version of each row. History (SCD Type 2) must be captured in dbt.
- Deletes in Postgres are not noticed. The source never deletes.
- A row that arrives late with an `updated_at` below the cursor is missed. Load after a replayed day is
  complete, or use `make load-shop FULL=1`.
- After `make reset-pg` the cursor is ahead of the source, so `FULL=1` is required.
- A new column in Postgres is added to RAW automatically. A changed type arrives as a second column,
  such as `price__v_text`.
- dlt keeps its uploaded files in the staging tables' internal stages. They are small here; the runbook
  says how to clear them.
