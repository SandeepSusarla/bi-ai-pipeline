-- Shared with the partner: one row per delivered order and product category, without IDs, places
-- below state, exact dates or amounts. Only rows of groups that the monthly view also publishes,
-- or counting these rows would rebuild the suppressed groups.
SELECT
    delivery_key,
    customer_state,
    product_category,
    purchase_month,
    is_on_time,
    delivery_days_band,
    is_fx_rate_carried_forward,
    is_customer_address_inferred,
    data_as_of
FROM {{ ref('int_partner_deliveries') }}
WHERE is_publishable
