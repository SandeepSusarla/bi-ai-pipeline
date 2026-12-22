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

## Published: ANALYTICS.MARTS (star schema)
- **Owner:** dbt project `dbt/` (role TRANSFORMER)
- **Consumers:** Power BI (exposure `power_bi_sales`), ask-data app (exposure `ask_data_app`), both as REPORTER
- **Refresh:** after every load, `make dbt-build` (Airflow's `daily_pipeline` does this). Facts are incremental; dimensions are rebuilt.
- **Column descriptions:** in `dbt/models/marts/_marts__models.yml`, also written to Snowflake `COMMENT`s.
- **Currency:** amounts end in `_brl` or `_usd`. USD uses the latest ECB rate on or before the purchase date.

| Table | Grain / primary key | Main joins |
|-------|---------------------|------------|
| fct_order_items | one row per item: (order_id, order_item_id) | product_id, seller_id, customer_sk, purchase_date |
| fct_orders | one row per order: order_id | customer_sk, purchase_date |
| fct_payments | one row per payment: (order_id, payment_sequential) | order_id, customer_sk, purchase_date |
| dim_customers | one row per address version: customer_sk; person = customer_unique_id | SCD2: `valid_from <= t < valid_to`, `is_current` |
| dim_products | product_id | |
| dim_sellers | seller_id | |
| dim_date | date_day, 2016-01-01 to 2020-12-31 | |

- **Rules consumers can rely on (dbt tests):** unique and not-null keys; every fact key exists in its dimension;
  order_status is one of 8 values; review_score is 1 to 5; prices and payments are not negative; one current
  version per person.
- **Rules to know:**
  - Payment amounts are only in fct_payments and as an order total in fct_orders. Never sum payments over items.
  - An order with several reviews shows the latest one (`review_count` says how many).
  - A customer is a person (`customer_unique_id`), not a `customer_id`. `customer_sk` is their address at purchase.
  - Address history: snapshot from 2026-12-21; earlier addresses rebuilt once from RAW (`version_source`).
    Each person's earliest known version is stretched back to 1900; orders in that stretch have
    `is_customer_address_inferred = true` (13 orders at the time of writing).
  - `is_fx_rate_carried_forward = true` means the purchase day had no ECB rate (weekend or holiday): about 24% of items.
  - Rows deleted in the source stay in the facts until a full refresh.
- **Known warnings (not failures):** about 775 orders have no items; 1 order has no payment; a few orders have an
  inferred customer address. Two orders whose address went A → B → A before the snapshot show A.
- **PII:** city, state, zip prefix and coordinates are quasi-identifiers; they will be generalised in SHARE (Phase 6).
- **Change policy:** a renamed or removed column is a breaking change: record it in a decision and update both exposures first.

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
