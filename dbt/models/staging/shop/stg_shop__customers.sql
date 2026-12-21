-- One row per customer_id. dlt already typed these columns, so staging only renames.
SELECT
    customer_id,
    customer_unique_id,
    customer_zip_code_prefix,
    customer_city,
    customer_state,
    created_at,
    updated_at,
    TO_TIMESTAMP_LTZ(SPLIT_PART(_dlt_load_id, '.', 1)::NUMBER) AS loaded_at
FROM {{ source('shop', 'customers') }}
