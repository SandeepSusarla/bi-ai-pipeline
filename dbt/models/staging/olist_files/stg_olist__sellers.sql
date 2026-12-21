SELECT
    seller_id,
    seller_zip_code_prefix,
    seller_city,
    seller_state,
    _loaded_at AS loaded_at
FROM {{ source('olist_files', 'sellers') }}
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY seller_id ORDER BY _loaded_at DESC, _source_file DESC, _source_row DESC
) = 1
