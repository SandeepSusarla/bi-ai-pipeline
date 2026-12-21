-- Addresses a person had BEFORE the snapshot started recording, rebuilt once from RAW.
--
-- Olist issues a customer_id per order, and each customer_id row keeps the address given with
-- that order. So older addresses are still visible in RAW for people whose rows disagree, e.g.
-- rows at A (2017-02) and B (2017-08): the snapshot only knows B. This model recovers A.
--
-- Built ONCE and then frozen, like a snapshot:
--   * a replayed move rewrites every row of the person, so recomputing later would lose (or
--     invent) history, and orphan fact rows that already point at these versions;
--   * incremental runs add nothing (AND FALSE), and full_refresh=false makes --full-refresh skip it;
--   * it lives in SNAPSHOTS, non-transient, because it can't be rebuilt either.
{{
    config(
        materialized='incremental',
        incremental_strategy='append',
        full_refresh=false,
        schema='SNAPSHOTS',
        transient=false
    )
}}

WITH customers AS (
    SELECT * FROM {{ ref('stg_shop__customers') }}
),

first_version AS (
    -- The oldest version the snapshot recorded for each person.
    SELECT
        customer_unique_id,
        customer_zip_code_prefix,
        customer_city,
        customer_state,
        dbt_valid_from AS captured_from
    FROM {{ ref('snap_customers') }}
    QUALIFY ROW_NUMBER() OVER (PARTITION BY customer_unique_id ORDER BY dbt_valid_from) = 1
),

rows_in_order AS (
    SELECT
        customer_unique_id,
        customer_id,
        customer_zip_code_prefix,
        customer_city,
        customer_state,
        created_at,
        customer_zip_code_prefix || '|' || customer_city || '|' || customer_state AS address_key,
        LAG(customer_zip_code_prefix || '|' || customer_city || '|' || customer_state) OVER (
            PARTITION BY customer_unique_id ORDER BY created_at, customer_id
        ) AS previous_address_key
    FROM customers
),

-- Gaps and islands: a new "island" (version) starts wherever the address differs from the
-- previous row's. Its first row's created_at is when that address was first recorded.
islands AS (
    SELECT *
    FROM rows_in_order
    WHERE previous_address_key IS NULL OR address_key <> previous_address_key
)

SELECT
    islands.customer_unique_id,
    islands.customer_zip_code_prefix,
    islands.customer_city,
    islands.customer_state,
    islands.created_at AS recorded_from,
    islands.customer_id AS source_customer_id
FROM islands
INNER JOIN first_version ON islands.customer_unique_id = first_version.customer_unique_id
WHERE
    -- Only history before the snapshot began; from there on the snapshot owns it.
    islands.created_at < first_version.captured_from
    -- An island at the snapshot's own address before it began means the rows were rewritten by a
    -- move: the address they had then is gone from RAW, so nothing can be recovered.
    AND islands.address_key
    <> first_version.customer_zip_code_prefix || '|' || first_version.customer_city || '|' || first_version.customer_state
    {% if is_incremental() %}
        -- Frozen after the first build.
        AND FALSE
    {% endif %}
