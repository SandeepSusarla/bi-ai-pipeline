WITH sellers AS (
    SELECT * FROM {{ ref('stg_olist__sellers') }}
),

geo AS (
    SELECT * FROM {{ ref('stg_olist__geolocation') }}
)

SELECT
    sellers.seller_id,
    sellers.seller_zip_code_prefix,
    sellers.seller_city,
    sellers.seller_state,
    geo.latitude AS seller_latitude,
    geo.longitude AS seller_longitude
FROM sellers
LEFT JOIN geo ON sellers.seller_zip_code_prefix = geo.zip_code_prefix
