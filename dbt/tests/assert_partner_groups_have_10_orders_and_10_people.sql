-- Recounts every published group from the marts, without using is_publishable, for BOTH views.
-- Returns the groups that break the contract: fewer than 10 orders or 10 different people.
-- The 10 is written out on purpose: changing the dbt var must not change the promise.
WITH published AS (
    SELECT
        customer_state,
        product_category,
        purchase_month
    FROM {{ ref('fct_partner_deliveries') }}
    UNION DISTINCT
    SELECT
        customer_state,
        product_category,
        purchase_month
    FROM {{ ref('fct_partner_delivery_monthly') }}
),

recounted AS (
    SELECT
        customers.customer_state,
        products.product_category,
        DATE_TRUNC(MONTH, orders.purchase_date)::DATE AS purchase_month,
        COUNT(DISTINCT orders.order_id) AS order_count,
        COUNT(DISTINCT orders.customer_unique_id) AS person_count
    FROM {{ ref('fct_orders') }} AS orders
    INNER JOIN {{ ref('fct_order_items') }} AS items ON orders.order_id = items.order_id
    INNER JOIN {{ ref('dim_products') }} AS products ON items.product_id = products.product_id
    INNER JOIN {{ ref('dim_customers') }} AS customers ON orders.customer_sk = customers.customer_sk
    WHERE orders.order_status = 'delivered' AND orders.delivered_to_customer_at IS NOT NULL
    GROUP BY customers.customer_state, products.product_category, DATE_TRUNC(MONTH, orders.purchase_date)::DATE
)

SELECT
    published.*,
    recounted.order_count,
    recounted.person_count
FROM published
LEFT JOIN recounted
    ON
        published.customer_state = recounted.customer_state
        AND published.product_category = recounted.product_category
        AND published.purchase_month = recounted.purchase_month
WHERE COALESCE(recounted.order_count, 0) < 10 OR COALESCE(recounted.person_count, 0) < 10
