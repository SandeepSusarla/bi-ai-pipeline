-- One row per payment, key (order_id, payment_sequential). Payment amounts live only here and as
-- an order total in fct_orders, never on item rows: an order with 3 items and 2 payments would
-- otherwise count each payment 3 times.
{{
    config(
        materialized='incremental',
        unique_key=['order_id', 'payment_sequential'],
        incremental_strategy='merge',
        on_schema_change='append_new_columns'
    )
}}

WITH orders AS (
    SELECT * FROM {{ ref('stg_shop__orders') }}
),

payments AS (
    SELECT * FROM {{ ref('stg_shop__order_payments') }}
),

{% if is_incremental() %}
    -- {{ this }} is this model's own table. Re-read a few days before its newest row, so a row
    -- that arrived late with an older updated_at is still picked up. The MERGE makes that safe.
    watermark AS (
        SELECT DATEADD(DAY, -{{ var('lookback_days') }}, MAX(updated_at)) AS updated_since
        FROM {{ this }}
    ),
{% endif %}

changed_payments AS (
    SELECT
        payments.*,
        orders.customer_id,
        orders.purchased_at,
        orders.purchase_date,
        -- The order counts too, so a payment whose order arrived after it is picked up then.
        GREATEST(payments.updated_at, orders.updated_at) AS row_updated_at
    FROM payments
    INNER JOIN orders ON payments.order_id = orders.order_id
    {% if is_incremental() %}
        WHERE GREATEST(payments.updated_at, orders.updated_at) >= (SELECT w.updated_since FROM watermark AS w)
    {% endif %}
)

SELECT
    changed_payments.order_id,
    changed_payments.payment_sequential,
    changed_payments.customer_id,
    id_map.customer_unique_id,
    customers.customer_sk,
    -- True when the order is older than any address we know for the person, so the earliest
    -- known address was assumed (dim_customers' 1900 stretch).
    changed_payments.purchased_at < customers.recorded_from AS is_customer_address_inferred,
    changed_payments.purchased_at,
    changed_payments.purchase_date,
    changed_payments.payment_type,
    changed_payments.payment_installments,
    changed_payments.payment_value_brl,
    fx.brl_to_usd_rate,
    -- True on weekends and holidays: the rate is the last one published before the purchase day.
    fx.is_carried_forward AS is_fx_rate_carried_forward,
    ROUND(changed_payments.payment_value_brl * fx.brl_to_usd_rate, 2) AS payment_value_usd,
    changed_payments.row_updated_at AS updated_at
FROM changed_payments
LEFT JOIN {{ ref('int_customer_id_map') }} AS id_map
    ON changed_payments.customer_id = id_map.customer_id
LEFT JOIN {{ ref('dim_customers') }} AS customers
    ON
        id_map.customer_unique_id = customers.customer_unique_id
        AND changed_payments.purchased_at >= customers.valid_from
        AND changed_payments.purchased_at < customers.valid_to
LEFT JOIN {{ ref('int_fx_rates_daily') }} AS fx
    ON changed_payments.purchase_date = fx.date_day
