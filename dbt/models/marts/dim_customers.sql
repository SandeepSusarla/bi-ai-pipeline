-- One row per version of a person's address (SCD Type 2), from the snapshot.
-- Join a fact to the version current at purchase:
--     purchased_at >= valid_from AND purchased_at < valid_to
-- or to today's address with is_current.
WITH versions AS (
    SELECT * FROM {{ ref('snap_customers') }}
),

geo AS (
    SELECT * FROM {{ ref('stg_olist__geolocation') }}
)

SELECT
    versions.dbt_scd_id AS customer_sk,
    versions.customer_unique_id,
    versions.customer_zip_code_prefix,
    versions.customer_city,
    versions.customer_state,
    geo.latitude AS customer_latitude,
    geo.longitude AS customer_longitude,
    -- History starts at the first snapshot. The first version is stretched back to 1900, so orders
    -- placed before it was captured still find an address (the oldest one we know).
    IFF(
        ROW_NUMBER() OVER (PARTITION BY versions.customer_unique_id ORDER BY versions.dbt_valid_from) = 1,
        '1900-01-01'::TIMESTAMP_NTZ,
        versions.dbt_valid_from
    ) AS valid_from,
    versions.dbt_valid_to AS valid_to,
    versions.dbt_valid_to = '9999-12-31'::TIMESTAMP_NTZ AS is_current
FROM versions
LEFT JOIN geo ON versions.customer_zip_code_prefix = geo.zip_code_prefix
