-- Both views must publish the same groups with the same number of orders, and all of them: each
-- group must appear three times, once from the private table and once from each view.
-- This also proves the other tests saw rows: if the row access policy hid rows from TRANSFORMER,
-- the views would have fewer groups than the private table and this test would fail.
WITH all_groups AS (
    SELECT
        customer_state,
        product_category,
        purchase_month,
        COUNT(*) AS order_count
    FROM {{ ref('int_partner_deliveries') }}
    WHERE is_publishable
    GROUP BY customer_state, product_category, purchase_month
    UNION ALL
    SELECT
        customer_state,
        product_category,
        purchase_month,
        COUNT(*) AS order_count
    FROM {{ ref('fct_partner_deliveries') }}
    GROUP BY customer_state, product_category, purchase_month
    UNION ALL
    SELECT
        customer_state,
        product_category,
        purchase_month,
        order_count
    FROM {{ ref('fct_partner_delivery_monthly') }}
)

SELECT
    customer_state,
    product_category,
    purchase_month,
    order_count,
    COUNT(*) AS found_in
FROM all_groups
GROUP BY customer_state, product_category, purchase_month, order_count
HAVING COUNT(*) <> 3
