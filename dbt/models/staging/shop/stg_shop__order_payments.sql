SELECT
    order_id,
    payment_sequential,
    payment_type,
    payment_installments,
    payment_value AS payment_value_brl,
    created_at,
    updated_at,
    TO_TIMESTAMP_LTZ(SPLIT_PART(_dlt_load_id, '.', 1)::NUMBER) AS loaded_at
FROM {{ source('shop', 'order_payments') }}
