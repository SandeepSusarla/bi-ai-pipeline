SELECT
    product_category_name AS category_name_pt,
    product_category_name_english AS category_name_en,
    _loaded_at AS loaded_at
FROM {{ source('olist_files', 'category_translation') }}
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY product_category_name ORDER BY _loaded_at DESC, _source_file DESC, _source_row DESC
) = 1
