# 0005: dbt Core builds a star schema with incremental facts and SCD2 customers

- **Status:** accepted
- **Date:** 2026-12-21

## Context
RAW holds three kinds of data: typed, merged shop tables (latest version only), append-only text files
that can contain the same file twice, and daily exchange rates with gaps. Power BI and the ask-data app
need a star schema whose facts stay correct while order statuses change after purchase, and whose
customer dimension keeps address history that RAW does not keep.

## Decision
- **dbt Core 1.12 with dbt-snowflake**, in its own uv group. dbt now announces a v2 as the default
  for new projects. We stay on Core v1: CLAUDE.md names dbt Core, and Astronomer Cosmos (Phase 5) is built
  around it. Revisit when Cosmos supports v2.
- **Layers and materializations:** staging and intermediate are views (always current, no storage);
  marts are tables; the three facts are incremental MERGEs. All build into the existing
  `ANALYTICS.STAGING / INTERMEDIATE / MARTS`, named exactly (`generate_schema_name` override).
- **Staging rules:** file tables keep the latest `_LOADED_AT` per key (`QUALIFY ROW_NUMBER()`); geolocation
  is reduced to one row per zip prefix **in staging**, so nothing can join to the 1M-row table; FX is
  forward-filled with `ASOF JOIN`; categories fall back from English to Portuguese to 'unknown'.
- **Grain:** `fct_order_items` (order_id, order_item_id), `fct_orders` (order_id),
  `fct_payments` (order_id, payment_sequential). Payment amounts never sit on item rows.
- **Incremental watermark = updated_at, not purchase date**, minus `lookback_days` (3). Item and payment rows
  use `GREATEST(own updated_at, order updated_at)` because they carry order attributes. `fct_orders` also
  keeps a second watermark on the review load time, because files and the shop run on different clocks.
- **Reviews: the latest per order** (review_created_at, then review_answered_at, then review_id).
  `review_count` keeps the number. Tested unique, with a unit test.
- **Customers: SCD2 with a dbt snapshot** on customer_unique_id, timestamp strategy on
  `address_valid_from` = MIN(updated_at) of the person's rows at the current address. It lives in its own
  schema, `ANALYTICS.SNAPSHOTS` (script 09), as a non-transient table. Facts store `customer_sk`, the version
  current at purchase, found with a point-in-time join.
- **Tests:** generic tests on every grain, relationship, status, score and amount; dbt_utils for composite
  keys and ranges; one singular test; three unit tests. dbt-expectations is not used: dbt_utils covered every
  case. A pytest check on the manifest enforces descriptions, prefixes, tests and exposures.
- **Freshness on load time** (`_dlt_load_id`, `_loaded_at`), warn after 26 h, error after 50 h. Static files
  have no freshness check.
- **CI without Snowflake:** `dbt parse` and sqlfluff with dummy credentials. sqlfluff uses the jinja templater
  with dbt builtins, because the dbt templater opens a connection even to compile.

## Alternatives considered
- **Incremental on purchase date:** simple partitions, but a status change on an old order would never be seen.
- **`append` or `delete+insert` strategies:** append duplicates changed rows; delete+insert is no better than
  MERGE at this size.
- **Snapshot `check` strategy on city/state/zip:** no helper column needed, but versions get the run time (2026)
  as `dbt_valid_from`, so 2018 orders can't find their address.
- **SCD2 hand-written in an incremental model:** full control, but we'd maintain the expire-and-insert logic
  that the snapshot already provides.
- **Snapshot in MARTS:** no new schema, but a `dbt run --full-refresh` or a careless `DROP` there would lose
  history that can't be rebuilt.
- **Geolocation reduced in an intermediate model:** follows the "staging is 1:1" convention, but leaves a
  many-row model that someone could join to.
- **dbt templater for sqlfluff:** more accurate, but needs a Snowflake connection in CI.

## Consequences
- Deletes in the source are not caught by the incremental facts. The shop never deletes; `make dbt-build FULL=1` rebuilds.
- A row whose `updated_at` is more than 3 days older than the newest row in a fact is missed. Raise
  `lookback_days` or rebuild with `FULL=1`.
- Address history starts at the first snapshot (2026-12-21, one version per person). Moves already collapsed in
  RAW.SHOP before then are lost; each person's first version is stretched back to 1900.
- Snapshots must run after every shop load, or intermediate moves are missed. Phase 5's DAG does this.
- Marts are transient (no Fail-safe), which is cheaper; they can always be rebuilt from RAW.
- The dimension tables are rebuilt on every run; Power BI sees them replaced atomically.
