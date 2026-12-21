SELECT
    order_id,
    customer_id,
    order_status,
    order_purchase_timestamp AS purchased_at,
    order_purchase_timestamp::DATE AS purchase_date,
    order_approved_at AS approved_at,
    order_delivered_carrier_date AS delivered_to_carrier_at,
    order_delivered_customer_date AS delivered_to_customer_at,
    order_estimated_delivery_date::DATE AS estimated_delivery_date,
    created_at,
    updated_at,
    TO_TIMESTAMP_LTZ(SPLIT_PART(_dlt_load_id, '.', 1)::NUMBER) AS loaded_at
FROM {{ source('shop', 'orders') }}
