# Data contract

Agreements between data producers and consumers. One section per published dataset.

<!-- Copy this block per dataset.
## <dataset name>
- **Owner:**
- **Location:** DATABASE.SCHEMA.TABLE
- **Consumers:**
- **Grain:** one row per ...
- **Refresh:** schedule and freshness SLA
- **Primary key:**

| Column | Type | Nullable | Description | PII |
|--------|------|----------|-------------|-----|

- **Quality checks (dbt tests):**
- **Change policy:** how breaking changes are announced
-->

## Source: PostgreSQL `shop` schema (Olist orders, replayed daily)
- **Owner:** ingestion (`ingestion/load_postgres.py`, `ingestion/replay.py`)
- **Location:** local PostgreSQL 16, database `olist`, schema `shop`
- **Consumers:** `ingestion/load_shop.py` (dlt) into `RAW.SHOP`
- **Refresh:** one simulated business day per `make replay DATE=…`; see [decision 0002](decisions/0002-replay-simulated-oltp.md)
- **Change detection:** every table has `created_at` and `updated_at` (simulated business time).
  Rows are updated in place and never deleted.

| Table | Primary key | Grain | Updated after insert? |
|-------|-------------|-------|-----------------------|
| customers | customer_id | one row per customer_id (Olist issues one per order) | yes: city/zip/state when the person moves |
| orders | order_id | one row per order | yes: status and event timestamps |
| order_items | order_id, order_item_id | one row per item in an order | no |
| order_payments | order_id, payment_sequential | one row per payment of an order | no |
| replay_log | replay_date | one row per replayed day (audit) | yes on a re-run |

- **Loaded into:** `RAW.SHOP.{CUSTOMERS, ORDERS, ORDER_ITEMS, ORDER_PAYMENTS}`: the latest version of each row, with
  the Postgres types, plus `_DLT_LOAD_ID` and `_DLT_ID`.
- **Rule for producers:** every change must raise `updated_at`, or the load will not see it.
- **PII:** `customer_zip_code_prefix`, `customer_city` and `customer_state` are quasi-identifiers. They will be generalised in the SHARE product.
- **Person key:** `customer_unique_id` identifies a person. It repeats across `customer_id`s, so SCD2 history is tracked on it.

## Source: Olist files (products, sellers, reviews, geolocation, category translation)
- **Location:** `s3://<bucket>/raw/olist/<table>/`, uploaded from `data/olist/` and `landing/reviews/`.
  Reviews arrive as one `history_before_2018-01-01.csv`, then one `<date>.csv` per day.
- **Loaded into:** `RAW.OLIST_FILES.{PRODUCTS, SELLERS, GEOLOCATION, CATEGORY_TRANSLATION, REVIEWS}`.
  All source columns are text, plus `_SOURCE_FILE`, `_SOURCE_ROW` and `_LOADED_AT`.
- **Append-only:** a changed file is loaded again next to its old rows. Consumers must keep the latest load per key.
- **Required columns:** product_id, seller_id, geolocation_zip_code_prefix, product_category_name (translation),
  review_id and order_id. A file with one of these empty is rejected whole and recorded in `RAW.AUDIT.LOAD_AUDIT`.
- **Format:** CSV with a header, comma-separated, `"` quoted. Review comments contain embedded newlines,
  so files must be read with a CSV parser (Snowflake `FIELD_OPTIONALLY_ENCLOSED_BY = '"'`), never line by line.

## Source: Frankfurter API (BRL → USD)
- **Location:** https://api.frankfurter.dev/v1, `ingestion/frankfurter.py`
- **Grain:** one rate per ECB business day. No rows for weekends or holidays, which are forward-filled in dbt.
- **Loaded into:** `RAW.FX.DAILY_RATES`, 2016-09-02 to 2018-10-17: `RATE_DATE`, `BASE`, `QUOTE`, `RATE NUMBER(18,8)`,
  plus `_DLT_LOAD_ID` and `_DLT_ID`. 1 BRL = `RATE` USD.

## Known data quality issues (from [data-profile.md](data-profile.md))
| Source | Issue | How we handle it |
|--------|-------|------------------|
| reviews | 814 duplicate `review_id`s (the same review attached to several orders) | key on (review_id, order_id) |
| reviews | 551 extra reviews on orders that already have one | keep all; the mart uses the latest per order |
| reviews | `review_creation_date` ends 2018-08-31, orders run to 2018-10-17 | replay writes header-only files after that |
| customers | `customer_unique_id` repeats (3,345 extra rows); 39 people appear in 2 states | SCD2 on customer_unique_id; a move rewrites all rows |
| orders | 160 null `order_approved_at`, 1,783 null carrier date, 2,965 null delivered date | expected for undelivered or canceled orders |
| orders | 775 orders have no items; 1 has no payment | keep; flag in dbt tests as warnings |
| geolocation | 261,831 fully duplicated rows; many coordinates per zip prefix | deduplicate and average per zip prefix in dbt |
| products | 2 categories missing from the translation file (`pc_gamer`, `portateis_cozinha_e_preparadores_de_alimentos`) | fall back to the Portuguese name |
| all files | zip prefixes have leading zeros | always load as text |
