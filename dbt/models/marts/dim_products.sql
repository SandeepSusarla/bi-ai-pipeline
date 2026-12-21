WITH products AS (
    SELECT * FROM {{ ref('stg_olist__products') }}
),

translation AS (
    SELECT * FROM {{ ref('stg_olist__category_translation') }}
)

SELECT
    products.product_id,
    -- English when translated; else the Portuguese name (2 categories have no translation);
    -- else 'unknown' (610 products have no category).
    COALESCE(translation.category_name_en, products.category_name_pt, 'unknown') AS product_category,
    products.category_name_pt AS product_category_pt,
    translation.category_name_en IS NOT NULL AS is_category_translated,
    products.product_name_length,
    products.product_description_length,
    products.product_photos_qty,
    products.product_weight_g,
    products.product_length_cm,
    products.product_height_cm,
    products.product_width_cm
FROM products
LEFT JOIN translation ON products.category_name_pt = translation.category_name_pt
