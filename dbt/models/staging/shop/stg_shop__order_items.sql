SELECT
    order_id,
    order_item_id,
    product_id,
    seller_id,
    shipping_limit_date AS shipping_limit_at,
    price AS price_brl,
    freight_value AS freight_value_brl,
    created_at,
    updated_at,
    TO_TIMESTAMP_LTZ(SPLIT_PART(_dlt_load_id, '.', 1)::NUMBER) AS loaded_at
FROM {{ source('shop', 'order_items') }}
