-- One row per delivered order and product category: everything both partner views need.
-- Private: it holds the real order and person IDs, and stays in ANALYTICS.
--
-- A table, not a view, for three reasons: the salt stays out of the shared views' definitions;
-- data and data_as_of change together; and if a mart's own tests fail, this isn't rebuilt, so the
-- partner keeps the last good data with its true date.
WITH order_categories AS (
    -- An order with two categories counts once in each.
    SELECT
        items.order_id,
        products.product_category,
        SUM(items.freight_value_usd) AS freight_usd
    FROM {{ ref('fct_order_items') }} AS items
    INNER JOIN {{ ref('dim_products') }} AS products ON items.product_id = products.product_id
    GROUP BY items.order_id, products.product_category
),

last_run AS (
    -- Start, not end: rows that changed during the load may have been missed.
    SELECT MAX(started_at) AS data_as_of
    FROM {{ source('audit', 'pipeline_runs') }}
    WHERE pipeline_name = 'shop' AND status = 'SUCCEEDED'
),

deliveries AS (
    SELECT
        orders.order_id,
        orders.customer_unique_id,
        customers.customer_state,
        order_categories.product_category,
        DATE_TRUNC(MONTH, orders.purchase_date)::DATE AS purchase_month,
        NOT orders.is_delivered_late AS is_on_time,
        orders.days_to_deliver,
        CASE
            WHEN orders.days_to_deliver <= 3 THEN '0-3'
            WHEN orders.days_to_deliver <= 7 THEN '4-7'
            WHEN orders.days_to_deliver <= 14 THEN '8-14'
            WHEN orders.days_to_deliver <= 21 THEN '15-21'
            ELSE '22+'
        END AS delivery_days_band,
        order_categories.freight_usd,
        orders.is_fx_rate_carried_forward,
        orders.is_customer_address_inferred,
        SHA2(
            '{{ partner_hash_salt() }}|' || orders.order_id || '|' || order_categories.product_category, 256
        ) AS delivery_key
    FROM {{ ref('fct_orders') }} AS orders
    INNER JOIN order_categories ON orders.order_id = order_categories.order_id
    -- The address at purchase, not today's.
    INNER JOIN {{ ref('dim_customers') }} AS customers ON orders.customer_sk = customers.customer_sk
    WHERE orders.order_status = 'delivered' AND orders.delivered_to_customer_at IS NOT NULL
)

SELECT
    deliveries.*,
    -- The suppression rule, in one place. A row is one order, so COUNT(*) counts orders.
    COUNT(*) OVER (
        PARTITION BY deliveries.customer_state, deliveries.product_category, deliveries.purchase_month
    ) >= {{ var('partner_min_group_size') }}
    AND COUNT(DISTINCT deliveries.customer_unique_id) OVER (
        PARTITION BY deliveries.customer_state, deliveries.product_category, deliveries.purchase_month
    ) >= {{ var('partner_min_group_size') }} AS is_publishable,
    last_run.data_as_of
FROM deliveries
CROSS JOIN last_run
