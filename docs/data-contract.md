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
- **PII:** `customer_zip_code_prefix`, `customer_city` and `customer_state` are quasi-identifiers. Only the state reaches the SHARE product.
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
- **PII:** city, state, zip prefix and coordinates are quasi-identifiers. Only the state reaches SHARE (see the partner product below).
- **Change policy:** a renamed or removed column is a breaking change: record it in a decision and update both exposures first.

## Published: SHARE.PARTNER (delivery performance for the logistics partner)
- **Owner:** dbt project `dbt/models/partner/` (role TRANSFORMER); entitlements and policies: SYSADMIN
- **Consumer:** the logistics partner, through the share `PARTNER_DELIVERY_SHARE` (exposure `logistics_partner_share`)
- **Contents:** delivered orders only. No customer or order IDs, zip codes, cities, exact dates, amounts per order or review data.
- **Refresh:** daily, by Airflow's `daily_pipeline`.
- **Freshness SLA:** `data_as_of` is less than 30 hours old. It is when the last successful shop load started. If a mart
  fails its own tests, the views keep the previous data and its older `data_as_of`. (The purchase dates are 2016-2018,
  because the shop is a replay.)
- **Suppression rule:** a group (state, category, purchase month) is published only with at least 10 orders **and** 10
  different customers. This holds for both views.
- **Row access:** a reader sees only the states it is entitled to, and an unknown reader sees nothing.

**`FCT_PARTNER_DELIVERY_MONTHLY`**: one row per (customer_state, product_category, purchase_month)

| Column | Type | Description |
|--------|------|-------------|
| customer_state | VARCHAR | State of the customer's address at purchase |
| product_category | VARCHAR | English; Portuguese if untranslated; `unknown` if missing |
| purchase_month | DATE | First day of the month |
| order_count | NUMBER(38,0) | Delivered orders, 10 or more |
| on_time_rate | NUMBER(5,4) | Share delivered on or before the promised date, 0 to 1 |
| avg_days_to_deliver | NUMBER(9,2) | Days from purchase to delivery |
| avg_freight_usd | NUMBER(12,2) | Freight per order for this category's items |
| carried_forward_fx_share | NUMBER(5,4) | Share of orders converted at an earlier day's rate (weekend or holiday) |
| inferred_address_share | NUMBER(5,4) | Share of orders whose state was assumed from a later address |
| data_as_of | TIMESTAMP_LTZ | See the SLA |

**`FCT_PARTNER_DELIVERIES`**: one row per delivered order and product category, key `delivery_key`

| Column | Type | Description |
|--------|------|-------------|
| delivery_key | VARCHAR | Salted hash, stable from day to day. NULL if the reader isn't entitled to it |
| customer_state, product_category, purchase_month | | As above |
| is_on_time | BOOLEAN | Delivered on or before the promised date |
| delivery_days_band | VARCHAR | `0-3`, `4-7`, `8-14`, `15-21` or `22+` |
| is_fx_rate_carried_forward | BOOLEAN | Purchase day had no ECB rate |
| is_customer_address_inferred | BOOLEAN | State was assumed from a later address |
| data_as_of | TIMESTAMP_LTZ | See the SLA |

No column is ever NULL, except a masked `delivery_key`.

- **Rules to know:**
  - An order with items in two categories counts once in each. Don't add `order_count` across categories.
  - Recent months keep growing as orders are delivered, and look faster than they are: the slow orders are still on their way.
  - A group appears once it reaches 10, so its first appearance is not its first order.
- **Quality checks (dbt):** names and types match this contract, checked before a view is replaced (`contract.enforced`);
  unique grain and key; rates from 0 to 1; no group under 10 orders (`accepted_range`) or 10 people (recounted from the marts);
  both views publish the same groups and counts; views are secure and their policies attached; freshness (warning).
- **Change policy:** a renamed or removed column, or a new `delivery_key` salt, is a breaking change: tell the partner 30 days ahead.
- **Why:** [decision 0007](decisions/0007-partner-data-privacy.md).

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
