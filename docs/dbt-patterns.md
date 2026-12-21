# dbt patterns and the Snowflake SQL they compile to

Every SQL block marked **compiled** below was copied from this project's own run on 2026-12-21
(`dbt/target/run/` and `dbt/logs/dbt.log`), lightly trimmed. To see it yourself after a build:
`dbt/target/compiled/` holds each model's SELECT, and `dbt/target/run/` holds the DDL/DML dbt sent.

Each section compares it with the hand-written version: PL/SQL, a Snowflake MERGE or an
Informatica mapping.

---

## 1. `source()` and `ref()`: names that become lineage

```sql
-- models/staging/shop/stg_shop__orders.sql (what you write)
SELECT order_id, ..., order_purchase_timestamp AS purchased_at, ...
FROM {{ source('shop', 'orders') }}
```

```sql
-- compiled: materialized='view' (the staging default in dbt_project.yml)
create or replace view ANALYTICS.STAGING.stg_shop__orders as (
    SELECT order_id, ..., order_purchase_timestamp AS purchased_at, ...
    FROM RAW.SHOP.orders
);
```

- `source('shop', 'orders')` becomes `RAW.SHOP.orders` (database and schema from `_shop__sources.yml`).
  `ref('stg_shop__orders')` becomes `ANALYTICS.STAGING.stg_shop__orders`.
- **What it replaces:** in Informatica you drew the workflow links by hand: session A, then session B.
  In PL/SQL you ordered the procedure calls in a driver package. Here dbt reads every `ref()`
  and `source()`, builds the dependency graph (the DAG) and runs models in that order, 4 at a time
  (`threads: 4`). Renaming a schema is one line in YAML, not a find-and-replace across every script.
- `generate_schema_name` (macros/) is why the schema is `STAGING`. dbt's default joins the profile's
  schema and the folder's `+schema` as `<target schema>_<custom schema>`, which would give `STAGING_STAGING`.

## 2. Latest load per key: `QUALIFY ROW_NUMBER()`

```sql
-- stg_olist__products.sql (compiled the same, only source() resolved)
SELECT product_id, ...
FROM RAW.OLIST_FILES.products
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY product_id ORDER BY _loaded_at DESC, _source_file DESC, _source_row DESC
) = 1
```

- **Hand-written equivalent (Oracle):**
  ```sql
  SELECT * FROM (
      SELECT p.*, ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY _loaded_at DESC) AS rn
      FROM raw_products p
  ) WHERE rn = 1;
  ```
  `QUALIFY` is Snowflake's shortcut for that wrapper: it filters on a window function, as `HAVING`
  filters on an aggregate.
- **Informatica:** a Sorter on (product_id, _loaded_at DESC) and then an Aggregator with
  "last row per group", or a Rank transformation with top 1.
- **Why it is needed:** RAW.OLIST_FILES is append-only. A reloaded file adds a second copy of every row,
  and the tie-breakers make the choice the same on every run.

## 3. Latest rate on or before a date: `ASOF JOIN`

```sql
-- int_fx_rates_daily.sql (compiled; the calendar comes from macros/calendar_days.sql)
SELECT calendar.date_day, rates.rate_date, rates.brl_to_usd_rate,
       calendar.date_day <> rates.rate_date AS is_carried_forward
FROM calendar
ASOF JOIN rates MATCH_CONDITION(calendar.date_day >= rates.rate_date)
```

- For each calendar day, `ASOF JOIN` picks **the one** rate row with the closest `rate_date` that is
  still `<=` the day. Saturday and Sunday get Friday's rate; a Monday holiday gets Friday's too.
  The build confirmed it: every Saturday and Sunday is carried forward, plus 10 ECB holidays.
- **Hand-written equivalents:**
  ```sql
  -- correlated subquery: correct, but runs once per day
  SELECT d.date_day,
         (SELECT r.rate FROM rates r WHERE r.rate_date <= d.date_day
          ORDER BY r.rate_date DESC FETCH FIRST 1 ROW ONLY) AS rate
  FROM calendar d;

  -- window: outer-join every day, then carry the last non-null value down
  SELECT d.date_day,
         LAST_VALUE(r.rate IGNORE NULLS) OVER (ORDER BY d.date_day
             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS rate
  FROM calendar d LEFT JOIN rates r ON r.rate_date = d.date_day;
  ```
- **Informatica:** an unconnected Lookup on the rates table with condition `rate_date <= in_date` and
  "Return Last Row" on multiple matches.
- **GENERATOR gotcha:** `ROWCOUNT` must be a literal number, not even `DATEDIFF('2016-01-01', '2020-12-31')`.
  Our first build failed on that, so the macro generates 20,000 rows and filters.

## 4. `table` materialization: drop and rebuild

```sql
-- compiled: dim_products, materialized='table' (the marts default)
create or replace transient table ANALYTICS.MARTS.dim_products as (
    WITH products AS (SELECT * FROM ANALYTICS.STAGING.stg_olist__products), ...
    SELECT products.product_id,
           COALESCE(translation.category_name_en, products.category_name_pt, 'unknown') AS product_category, ...
);
```

- **Hand-written equivalent:** `TRUNCATE` + `INSERT /*+ APPEND */ SELECT`, or an Informatica target with
  "Truncate target table". `CREATE OR REPLACE` is atomic: readers see the old table until the new one
  replaces it.
- **Transient:** dbt-snowflake's default. No 7-day Fail-safe, so storage is cheaper. That's safe because
  dbt can rebuild the table from RAW. The snapshot is the exception (section 6).
- `persist_docs` adds `COMMENT` clauses from the YAML descriptions, so Power BI and the ask-data app see them.

## 5. `incremental` materialization: your MERGE, generated

What you write (`fct_order_items.sql`, trimmed):

```sql
{{ config(materialized='incremental', unique_key=['order_id', 'order_item_id'],
          incremental_strategy='merge') }}
...
{% if is_incremental() %}
    watermark AS (
        SELECT DATEADD(DAY, -{{ var('lookback_days') }}, MAX(updated_at)) AS updated_since
        FROM {{ this }}
    ),
{% endif %}
changed_items AS (
    SELECT items.*, ..., GREATEST(items.updated_at, orders.updated_at) AS row_updated_at
    FROM items INNER JOIN orders ON items.order_id = orders.order_id
    {% if is_incremental() %}
        WHERE GREATEST(items.updated_at, orders.updated_at) >= (SELECT w.updated_since FROM watermark AS w)
    {% endif %}
)
SELECT ...
```

**First run** (the table doesn't exist, `is_incremental()` is false): the same `create or replace transient table ... as (SELECT ...)`
as section 4, with no WHERE. Result: 53,129 rows.

**Every later run, compiled.** Step 1 puts the changed rows in a temporary view:

```sql
create or replace temporary view ANALYTICS.MARTS.fct_order_items__dbt_tmp as (
    WITH orders AS (SELECT * FROM ANALYTICS.STAGING.stg_shop__orders),
         items  AS (SELECT * FROM ANALYTICS.STAGING.stg_shop__order_items),
    watermark AS (
        SELECT DATEADD(DAY, -3, MAX(updated_at)) AS updated_since
        FROM ANALYTICS.MARTS.fct_order_items          -- {{ this }}
    ),
    changed_items AS (
        SELECT items.*, ..., GREATEST(items.updated_at, orders.updated_at) AS row_updated_at
        FROM items INNER JOIN orders ON items.order_id = orders.order_id
        WHERE GREATEST(items.updated_at, orders.updated_at) >= (SELECT w.updated_since FROM watermark AS w)
    )
    SELECT ...
);
```

Step 2 merges them on the unique key:

```sql
merge into ANALYTICS.MARTS.fct_order_items as DBT_INTERNAL_DEST
    using ANALYTICS.MARTS.fct_order_items__dbt_tmp as DBT_INTERNAL_SOURCE
    on (DBT_INTERNAL_SOURCE.order_id = DBT_INTERNAL_DEST.order_id)
   and (DBT_INTERNAL_SOURCE.order_item_id = DBT_INTERNAL_DEST.order_item_id)
when matched then update set
    "ORDER_ID" = DBT_INTERNAL_SOURCE."ORDER_ID", ..., "UPDATED_AT" = DBT_INTERNAL_SOURCE."UPDATED_AT"
when not matched then insert ("ORDER_ID", "ORDER_ITEM_ID", ..., "UPDATED_AT")
    values ("ORDER_ID", "ORDER_ITEM_ID", ..., "UPDATED_AT");
```

The second run on unchanged data merged **1,596 rows**: exactly the 3-day lookback window, re-applied
with no effect.

**Compared with the MERGE you wrote by hand:**

| | Hand-written (PL/SQL / Snowflake) | dbt incremental |
|---|---|---|
| Watermark | `$$LastRunDate` in a parameter file or a control table, updated after the session | `MAX(updated_at)` read from the target itself. It can't drift from the data, and a failed run leaves it unchanged |
| Late rows | Often missed, or handled with `- 1` in the parameter | `lookback_days` re-reads 3 days; the MERGE makes that harmless |
| The statement | You wrote the column lists, and missed one when a column was added | Generated from the model's columns; `on_schema_change='append_new_columns'` adds new ones |
| Duplicates in the source | `ORA-30926: unable to get a stable set of rows` | Snowflake: `Duplicate row detected during DML action`. Same rule: one source row per key. That's why `fct_orders` has `SELECT DISTINCT order_id` |
| Deletes | A `WHEN MATCHED AND src.deleted = 'Y' THEN DELETE` branch, if there was a soft-delete flag | None. A row deleted in the source stays. `make dbt-build FULL=1` (`--full-refresh`) rebuilds from scratch |
| First load vs daily load | Two mappings, or a flag | One model; `is_incremental()` switches the WHERE on |

**The two-clock gotcha in `fct_orders`:** an order changes when the shop changes it (`updated_at`,
simulated **2018** business time) or when a review file arrives (`_loaded_at`, real **2026** load time).
One `MAX(GREATEST(both))` would sit in 2026 forever, and no shop change would ever pass the filter.
So the table stores both columns and checks each against its own maximum:

```sql
watermarks AS (
    SELECT DATEADD(DAY, -3, MAX(updated_at)) AS updated_since,
           COALESCE(MAX(review_loaded_at), '1900-01-01'::TIMESTAMP_LTZ) AS reviews_loaded_since
    FROM ANALYTICS.MARTS.fct_orders
),
changed_orders AS (
    SELECT DISTINCT order_id FROM (
        SELECT order_id FROM orders   WHERE updated_at >= (SELECT updated_since FROM watermarks)
        UNION ALL SELECT order_id FROM items    WHERE ...
        UNION ALL SELECT order_id FROM payments WHERE ...
        UNION ALL SELECT order_id FROM reviews  WHERE loaded_at >= (SELECT reviews_loaded_since FROM watermarks)
    )
)
```

**The carried-attribute gotcha in `fct_order_items`:** items are never updated in the source, but each
item row carries its order's **status**, and that changes. A filter on `items.updated_at` alone would leave
"shipped" on the item row forever. Hence `GREATEST(items.updated_at, orders.updated_at)`.

## 6. Snapshot: SCD Type 2 in one MERGE

What you write (`snapshots/snap_customers.yml`):

```yaml
relation: ref('int_customers__current_address')
config: {unique_key: customer_unique_id, strategy: timestamp, updated_at: address_valid_from,
         hard_deletes: ignore, dbt_valid_to_current: "'9999-12-31'::TIMESTAMP_NTZ"}
```

**Compiled, step 1:** stage every change twice, once as an `insert` (new version) and once as an
`update` (close the old version):

```sql
create or replace temporary table ANALYTICS.SNAPSHOTS.SNAP_CUSTOMERS__dbt_tmp as (
    with snapshot_query as (
        select * from ANALYTICS.INTERMEDIATE.int_customers__current_address
    ),
    snapshotted_data as (            -- the current versions only
        select *, customer_unique_id as dbt_unique_key
        from ANALYTICS.SNAPSHOTS.SNAP_CUSTOMERS
        where dbt_valid_to = '9999-12-31'::TIMESTAMP_NTZ or dbt_valid_to is null
    ),
    insertions_source_data as (
        select *, customer_unique_id as dbt_unique_key,
               address_valid_from as dbt_updated_at,
               address_valid_from as dbt_valid_from,
               '9999-12-31'::TIMESTAMP_NTZ as dbt_valid_to,
               md5(coalesce(cast(customer_unique_id as varchar), '') || '|' ||
                   coalesce(cast(address_valid_from as varchar), '')) as dbt_scd_id
        from snapshot_query
    ),
    updates_source_data as (
        select *, customer_unique_id as dbt_unique_key,
               address_valid_from as dbt_updated_at,
               address_valid_from as dbt_valid_from,
               address_valid_from as dbt_valid_to     -- the old version ends when the new one starts
        from snapshot_query
    ),
    insertions as (                  -- new people, and people whose address changed
        select 'insert' as dbt_change_type, source_data.*
        from insertions_source_data as source_data
        left outer join snapshotted_data on snapshotted_data.dbt_unique_key = source_data.dbt_unique_key
        where snapshotted_data.dbt_unique_key is null
           or snapshotted_data.dbt_valid_from < source_data.address_valid_from
    ),
    updates as (                     -- the current version of people whose address changed
        select 'update' as dbt_change_type, source_data.*, snapshotted_data.dbt_scd_id
        from updates_source_data as source_data
        join snapshotted_data on snapshotted_data.dbt_unique_key = source_data.dbt_unique_key
        where snapshotted_data.dbt_valid_from < source_data.address_valid_from
    )
    select * from insertions union all select * from updates
);
```

**Step 2:** one MERGE applies both kinds of row:

```sql
merge into ANALYTICS.SNAPSHOTS.SNAP_CUSTOMERS as DBT_INTERNAL_DEST
    using ANALYTICS.SNAPSHOTS.SNAP_CUSTOMERS__dbt_tmp as DBT_INTERNAL_SOURCE
    on DBT_INTERNAL_SOURCE.dbt_scd_id = DBT_INTERNAL_DEST.dbt_scd_id
when matched
     and DBT_INTERNAL_DEST.dbt_valid_to = '9999-12-31'::TIMESTAMP_NTZ
     and DBT_INTERNAL_SOURCE.dbt_change_type in ('update', 'delete')
    then update set dbt_valid_to = DBT_INTERNAL_SOURCE.dbt_valid_to          -- expire
when not matched
     and DBT_INTERNAL_SOURCE.dbt_change_type = 'insert'
    then insert (CUSTOMER_UNIQUE_ID, ..., DBT_VALID_FROM, DBT_VALID_TO, DBT_SCD_ID)
         values (CUSTOMER_UNIQUE_ID, ..., DBT_VALID_FROM, DBT_VALID_TO, DBT_SCD_ID);  -- new version
```

**Compared with the SCD2 you built by hand:**

- **PL/SQL two-step:** `UPDATE dim SET end_date = :now, current_flag = 'N' WHERE key IN (changed)` and then
  `INSERT` the new versions, with a commit between them or a risk of half-done history. dbt does both in
  **one MERGE**. The trick is the ON clause: `dbt_scd_id` is a hash of (key, valid_from). The `update` row
  carries the *old* version's id, so it matches and expires it. The `insert` row has a *new* id, so it
  doesn't match and is inserted.
- **Informatica SCD2 wizard:** a Lookup on the dimension, an Expression comparing the columns (or an MD5),
  a Router into "new", "changed" and "unchanged", and two Update Strategies (`DD_INSERT`, `DD_UPDATE`) into
  two target instances. The CTEs above are those same steps: `snapshotted_data` is the Lookup,
  the `where ... <` is the change test, and `dbt_change_type` is the Router.
- **Change detection:** `strategy: timestamp` compares one column (`address_valid_from`), like comparing
  `src.last_update > dim.last_update`. `strategy: check` would compare a list of columns, like your MD5 of
  the attributes. We chose timestamp because it gives **business-time** `dbt_valid_from` values. `check`
  stamps versions with the run time (2026), and a 2018 order could then never find its address.
- **Why `address_valid_from` and not `updated_at`:** a new order creates a new customer_id row for the same
  person with a later `updated_at` but the same address. With `MAX(updated_at)` every repeat order would
  create a "new version" with nothing changed. `MIN(updated_at)` over the rows with the current address
  changes only on a move. Unit test `address_valid_from_changes_only_on_a_move` proves it.
- **Not transient:** `+transient: false` keeps Snowflake's 7-day Fail-safe on this table, because RAW.SHOP
  has only the latest version and history can't be rebuilt from it.

## 7. Using the SCD2 dimension: the point-in-time join

```sql
-- in every fact
LEFT JOIN ANALYTICS.MARTS.dim_customers AS customers
    ON  id_map.customer_unique_id = customers.customer_unique_id
    AND changed_items.purchased_at >= customers.valid_from
    AND changed_items.purchased_at <  customers.valid_to
```

- This is the `BETWEEN eff_date AND end_date` lookup you did for every SCD2 key lookup in Informatica.
  It's half-open (`>=` and `<`), so a purchase at the exact moment of a move matches one version, not two.
- `dbt_valid_to_current: '9999-12-31'` means current rows aren't NULL, so there's no `COALESCE` here.
- dim_customers stretches each person's **earliest known** version back to 1900, so every order finds a
  version. The facts flag orders that land in the stretch: `purchased_at < recorded_from` gives
  `is_customer_address_inferred`.

### History from before the snapshot: gaps and islands, built once

The snapshot only knows addresses from its first run on. But every order has its own customer_id row, and that
row kept the address given with the order. So RAW still shows older addresses for people whose rows disagree.
`int_customers__pre_snapshot_addresses` recovers them:

```sql
rows_in_order AS (
    SELECT ..., zip || '|' || city || '|' || state AS address_key,
           LAG(zip || '|' || city || '|' || state) OVER (
               PARTITION BY customer_unique_id ORDER BY created_at, customer_id) AS previous_address_key
    FROM customers
),
islands AS (                      -- a new version wherever the address changes
    SELECT * FROM rows_in_order
    WHERE previous_address_key IS NULL OR address_key <> previous_address_key
)
SELECT ... islands.created_at AS recorded_from
FROM islands JOIN first_version USING (customer_unique_id)
WHERE islands.created_at < first_version.captured_from          -- before the snapshot began
  AND islands.address_key <> <first_version's address>          -- not a row rewritten by a move
```

- **Compared to what I know:** the classic Oracle "gaps and islands" (`LAG` to mark change points). In
  Informatica: an Expression with variable ports holding the previous row's value, after a Sorter.
- **Why it's frozen:** a replayed move rewrites all the person's rows, so recomputing later would lose this
  history (or invent some). The model is incremental and adds nothing after its first build
  (`{% if is_incremental() %} AND FALSE {% endif %}`), and `full_refresh: false` makes `--full-refresh` skip it.
  It lives in SNAPSHOTS for the same reason the snapshot does.
- **Chaining in dim_customers:** seeded and snapshot versions are `UNION ALL`ed. A seeded version ends where
  the next begins (`LEAD(recorded_from)`); snapshot versions keep `dbt_valid_to`. The test
  `valid_from < valid_to` and the unit test `dim_customers_chains_seeded_and_snapshot_versions` guard against
  overlaps, which would fan out the facts.
- **Effect (QA, 2026-12-21):** orders that matched only through the 1900 stretch went from 107 (94 at a wrong
  address that RAW could correct) to 13 flagged ones, whose earlier address was overwritten in RAW by a replayed
  move. Two orders with an A → B → A address (both apparent typos) still show A.

**How `customer_id` maps to `customer_unique_id`:**

```sql
-- int_customer_id_map: one row per customer_id
SELECT customer_id, customer_unique_id FROM ANALYTICS.STAGING.stg_shop__customers;

-- the busiest person in our data has 10 customer_ids, one per order:
SELECT customer_unique_id, COUNT(*) AS customer_ids
FROM ANALYTICS.INTERMEDIATE.int_customer_id_map
GROUP BY 1 ORDER BY 2 DESC LIMIT 5;
```

So an order goes `orders.customer_id`, then `int_customer_id_map` gives `customer_unique_id`, then
`dim_customers` gives the version valid at `purchased_at`, which is `customer_sk`.

## 8. Tests compile to "SELECT the bad rows"

```sql
-- compiled: unique on fct_orders.order_id
select order_id as unique_field, count(*) as n_records
from ANALYTICS.MARTS.fct_orders
where order_id is not null
group by order_id
having count(*) > 1

-- compiled: relationships fct_order_items.customer_sk -> dim_customers.customer_sk
with child as (select customer_sk as from_field from ANALYTICS.MARTS.fct_order_items where customer_sk is not null),
     parent as (select customer_sk as to_field from ANALYTICS.MARTS.dim_customers)
select from_field from child left join parent on child.from_field = parent.to_field
where parent.to_field is null
```

- Zero rows means pass. With `severity: warn` the rows are reported but the build carries on (we do this for
  the 551 orders without items).
- **Compared with what you know:** the reconciliation queries you ran after a load ("any duplicate keys? any
  orphans?"), now written once in YAML and run on every build. Snowflake doesn't enforce PRIMARY KEY or
  FOREIGN KEY constraints, so these tests are what enforces them.
- `dbt build` runs each model's tests right after it. A failing test skips everything downstream, so bad
  data doesn't reach the marts. In our first build, 55 nodes were skipped behind 3 errors.
