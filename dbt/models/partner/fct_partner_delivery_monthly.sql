-- Shared with the partner: one row per customer state, product category and purchase month.
SELECT
    customer_state,
    product_category,
    purchase_month,
    COUNT(*)::NUMBER(38, 0) AS order_count,
    AVG(is_on_time::INT)::NUMBER(5, 4) AS on_time_rate,
    AVG(days_to_deliver)::NUMBER(9, 2) AS avg_days_to_deliver,
    AVG(freight_usd)::NUMBER(12, 2) AS avg_freight_usd,
    AVG(is_fx_rate_carried_forward::INT)::NUMBER(5, 4) AS carried_forward_fx_share,
    AVG(is_customer_address_inferred::INT)::NUMBER(5, 4) AS inferred_address_share,
    MAX(data_as_of)::TIMESTAMP_LTZ AS data_as_of
FROM {{ ref('int_partner_deliveries') }}
WHERE is_publishable
GROUP BY customer_state, product_category, purchase_month
