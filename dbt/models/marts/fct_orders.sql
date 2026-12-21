-- One row per order: status, delivery, item and payment totals, and its review (latest per order).
--
-- Two clocks, two watermarks. updated_at is simulated business time (2016-2018) from the shop;
-- review_loaded_at is real load time (2026) from the review files. One MAX over both would be
-- stuck in 2026 and never pick up a shop change again, so each is compared with its own column.
{{
    config(
        materialized='incremental',
        unique_key='order_id',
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

payments AS (
    SELECT * FROM {{ ref('stg_shop__order_payments') }}
),

reviews AS (
    SELECT * FROM {{ ref('int_order_reviews__latest') }}
),

{% if is_incremental() %}
    watermarks AS (
        SELECT
            DATEADD(DAY, -{{ var('lookback_days') }}, MAX(updated_at)) AS updated_since,
            COALESCE(MAX(review_loaded_at), '1900-01-01'::TIMESTAMP_LTZ) AS reviews_loaded_since
        FROM {{ this }}
    ),

    -- Orders with anything new; their totals are recomputed from all their rows below.
    -- DISTINCT matters: the MERGE fails if the same order_id arrives twice.
    changed_orders AS (
        SELECT DISTINCT order_id
        FROM (
            SELECT orders.order_id
            FROM orders
            WHERE orders.updated_at >= (SELECT w.updated_since FROM watermarks AS w)
            UNION ALL
            SELECT items.order_id
            FROM items
            WHERE items.updated_at >= (SELECT w.updated_since FROM watermarks AS w)
            UNION ALL
            SELECT payments.order_id
            FROM payments
            WHERE payments.updated_at >= (SELECT w.updated_since FROM watermarks AS w)
            UNION ALL
            SELECT reviews.order_id
            FROM reviews
            WHERE reviews.loaded_at >= (SELECT w.reviews_loaded_since FROM watermarks AS w)
        )
    ),
{% endif %}

item_totals AS (
    SELECT
        order_id,
        COUNT(*) AS item_count,
        SUM(price_brl) AS items_price_brl,
        SUM(freight_value_brl) AS freight_brl,
        MAX(updated_at) AS max_updated_at
    FROM items
    GROUP BY order_id
),

payment_totals AS (
    SELECT
        order_id,
        COUNT(*) AS payment_count,
        SUM(payment_value_brl) AS payment_total_brl,
        MAX(updated_at) AS max_updated_at
    FROM payments
    GROUP BY order_id
)

SELECT
    orders.order_id,
    orders.customer_id,
    id_map.customer_unique_id,
    customers.customer_sk,
    -- True when the order is older than any address we know for the person, so the earliest
    -- known address was assumed (dim_customers' 1900 stretch).
    orders.purchased_at < customers.recorded_from AS is_customer_address_inferred,
    orders.order_status,
    orders.purchased_at,
    orders.purchase_date,
    orders.approved_at,
    orders.delivered_to_carrier_at,
    orders.delivered_to_customer_at,
    orders.estimated_delivery_date,
    DATEDIFF(DAY, orders.purchased_at, orders.delivered_to_customer_at) AS days_to_deliver,
    orders.delivered_to_customer_at::DATE > orders.estimated_delivery_date AS is_delivered_late,
    COALESCE(item_totals.item_count, 0) AS item_count,
    COALESCE(item_totals.items_price_brl, 0) AS items_price_brl,
    COALESCE(item_totals.freight_brl, 0) AS freight_brl,
    COALESCE(item_totals.items_price_brl + item_totals.freight_brl, 0) AS order_total_brl,
    COALESCE(payment_totals.payment_count, 0) AS payment_count,
    COALESCE(payment_totals.payment_total_brl, 0) AS payment_total_brl,
    fx.brl_to_usd_rate,
    -- True on weekends and holidays: the rate is the last one published before the purchase day.
    fx.is_carried_forward AS is_fx_rate_carried_forward,
    ROUND(COALESCE(item_totals.items_price_brl + item_totals.freight_brl, 0) * fx.brl_to_usd_rate, 2) AS order_total_usd,
    ROUND(COALESCE(payment_totals.payment_total_brl, 0) * fx.brl_to_usd_rate, 2) AS payment_total_usd,
    reviews.review_id,
    reviews.review_score,
    reviews.review_created_at,
    COALESCE(reviews.review_count, 0) AS review_count,
    GREATEST(
        orders.updated_at,
        COALESCE(item_totals.max_updated_at, orders.updated_at),
        COALESCE(payment_totals.max_updated_at, orders.updated_at)
    ) AS updated_at,
    reviews.loaded_at AS review_loaded_at
FROM orders
{% if is_incremental() %}
    INNER JOIN changed_orders ON orders.order_id = changed_orders.order_id
{% endif %}
LEFT JOIN item_totals ON orders.order_id = item_totals.order_id
LEFT JOIN payment_totals ON orders.order_id = payment_totals.order_id
LEFT JOIN reviews ON orders.order_id = reviews.order_id
LEFT JOIN {{ ref('int_customer_id_map') }} AS id_map
    ON orders.customer_id = id_map.customer_id
LEFT JOIN {{ ref('dim_customers') }} AS customers
    ON
        id_map.customer_unique_id = customers.customer_unique_id
        AND orders.purchased_at >= customers.valid_from
        AND orders.purchased_at < customers.valid_to
LEFT JOIN {{ ref('int_fx_rates_daily') }} AS fx
    ON orders.purchase_date = fx.date_day
