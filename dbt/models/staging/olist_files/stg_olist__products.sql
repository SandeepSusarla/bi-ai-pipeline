-- One row per product: the text columns cast to numbers, from the latest load of each product_id.
-- A failed cast stops the build on purpose: COPY already rejected malformed files.
SELECT
    product_id,
    product_category_name AS category_name_pt,
    -- Olist's header says "lenght"; the typo stops here.
    product_name_lenght::INTEGER AS product_name_length,
    product_description_lenght::INTEGER AS product_description_length,
    product_photos_qty::INTEGER AS product_photos_qty,
    product_weight_g::INTEGER AS product_weight_g,
    product_length_cm::INTEGER AS product_length_cm,
    product_height_cm::INTEGER AS product_height_cm,
    product_width_cm::INTEGER AS product_width_cm,
    _loaded_at AS loaded_at
FROM {{ source('olist_files', 'products') }}
-- QUALIFY filters on a window function, like HAVING does on an aggregate.
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY product_id ORDER BY _loaded_at DESC, _source_file DESC, _source_row DESC
) = 1
