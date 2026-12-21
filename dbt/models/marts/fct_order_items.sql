-- One row per order item. Incremental: each run merges only items whose item OR order changed.
-- Docs: https://docs.getdbt.com/docs/build/incremental-models
{{
    config(
        materialized='incremental',
        unique_key=['order_id', 'order_item_id'],
        incremental_strategy='merge',
        on_schema_change='append_new_columns'
    )
}}

WITH orders AS (
    SELECT * FROM {{ ref('stg_shop__orders') }}
),

items AS (
    SELECT * FROM {{ ref('stg_shop__order_items') }}
),

{% if is_incremental() %}
    -- {{ this }} is this model's own table. Re-read a few days before its newest row, so a row
    -- that arrived late with an older updated_at is still picked up. The MERGE makes that safe.
    watermark AS (
        SELECT DATEADD(DAY, -{{ var('lookback_days') }}, MAX(updated_at)) AS updated_since
        FROM {{ this }}
    ),
{% endif %}

changed_items AS (
    SELECT
        items.*,
        orders.customer_id,
        orders.order_status,
        orders.purchased_at,
        orders.purchase_date,
        -- Items are never updated, but they carry the order's status, which is. So an item row
        -- changes when either changes.
        GREATEST(items.updated_at, orders.updated_at) AS row_updated_at
    FROM items
    INNER JOIN orders ON items.order_id = orders.order_id
    {% if is_incremental() %}
        WHERE GREATEST(items.updated_at, orders.updated_at) >= (SELECT w.updated_since FROM watermark AS w)
    {% endif %}
)

SELECT
    changed_items.order_id,
    changed_items.order_item_id,
    changed_items.product_id,
    changed_items.seller_id,
    changed_items.customer_id,
    id_map.customer_unique_id,
    customers.customer_sk,
    -- True when the order is older than any address we know for the person, so the earliest
    -- known address was assumed (dim_customers' 1900 stretch).
    changed_items.purchased_at < customers.recorded_from AS is_customer_address_inferred,
    changed_items.purchased_at,
    changed_items.purchase_date,
    changed_items.order_status,
    changed_items.shipping_limit_at,
    changed_items.price_brl,
    changed_items.freight_value_brl,
    changed_items.price_brl + changed_items.freight_value_brl AS item_total_brl,
    fx.brl_to_usd_rate,
    -- True on weekends and holidays: the rate is the last one published before the purchase day.
    fx.is_carried_forward AS is_fx_rate_carried_forward,
    ROUND(changed_items.price_brl * fx.brl_to_usd_rate, 2) AS price_usd,
    ROUND(changed_items.freight_value_brl * fx.brl_to_usd_rate, 2) AS freight_value_usd,
    ROUND((changed_items.price_brl + changed_items.freight_value_brl) * fx.brl_to_usd_rate, 2) AS item_total_usd,
    changed_items.row_updated_at AS updated_at
FROM changed_items
LEFT JOIN {{ ref('int_customer_id_map') }} AS id_map
    ON changed_items.customer_id = id_map.customer_id
-- Point-in-time join: the address version that was current when the order was placed.
LEFT JOIN {{ ref('dim_customers') }} AS customers
    ON
        id_map.customer_unique_id = customers.customer_unique_id
        AND changed_items.purchased_at >= customers.valid_from
        AND changed_items.purchased_at < customers.valid_to
LEFT JOIN {{ ref('int_fx_rates_daily') }} AS fx
    ON changed_items.purchase_date = fx.date_day
