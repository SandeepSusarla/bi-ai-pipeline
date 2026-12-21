-- One row per version of a person's address (SCD Type 2).
-- Versions come from two places:
--   * snapshot:        snap_customers, recorded by dbt from the first snapshot run onwards;
--   * seeded_from_raw: older addresses rebuilt once from RAW (int_customers__pre_snapshot_addresses).
-- Join a fact to the version current at purchase:
--     purchased_at >= valid_from AND purchased_at < valid_to
-- or to today's address with is_current.
WITH snapshot_versions AS (
    SELECT
        dbt_scd_id AS customer_sk,
        customer_unique_id,
        customer_zip_code_prefix,
        customer_city,
        customer_state,
        dbt_valid_from AS recorded_from,
        dbt_valid_to AS snapshot_valid_to,
        'snapshot' AS version_source
    FROM {{ ref('snap_customers') }}
),

seeded_versions AS (
    SELECT
        -- Same idea as dbt_scd_id (hash of person and start), with a prefix so it can't collide.
        MD5('seed|' || customer_unique_id || '|' || recorded_from::VARCHAR) AS customer_sk,
        customer_unique_id,
        customer_zip_code_prefix,
        customer_city,
        customer_state,
        recorded_from,
        NULL::TIMESTAMP_NTZ AS snapshot_valid_to,
        'seeded_from_raw' AS version_source
    FROM {{ ref('int_customers__pre_snapshot_addresses') }}
),

all_versions AS (
    SELECT * FROM snapshot_versions
    UNION ALL
    SELECT * FROM seeded_versions
),

chained AS (
    SELECT
        *,
        -- A seeded version ends where the next version starts (the next seed, or the snapshot's
        -- first version); snapshot versions keep the end dbt recorded.
        COALESCE(
            snapshot_valid_to,
            LEAD(recorded_from) OVER (PARTITION BY customer_unique_id ORDER BY recorded_from)
        ) AS valid_to,
        ROW_NUMBER() OVER (PARTITION BY customer_unique_id ORDER BY recorded_from) AS version_number
    FROM all_versions
),

geo AS (
    SELECT * FROM {{ ref('stg_olist__geolocation') }}
)

SELECT
    chained.customer_sk,
    chained.customer_unique_id,
    chained.customer_zip_code_prefix,
    chained.customer_city,
    chained.customer_state,
    geo.latitude AS customer_latitude,
    geo.longitude AS customer_longitude,
    -- The earliest known version is stretched back to 1900, so every order finds a version.
    -- Facts flag the orders that land in the stretch (is_customer_address_inferred).
    IFF(chained.version_number = 1, '1900-01-01'::TIMESTAMP_NTZ, chained.recorded_from) AS valid_from,
    chained.recorded_from,
    chained.valid_to,
    chained.version_number,
    chained.version_source,
    chained.valid_to = '9999-12-31'::TIMESTAMP_NTZ AS is_current
FROM chained
LEFT JOIN geo ON chained.customer_zip_code_prefix = geo.zip_code_prefix
