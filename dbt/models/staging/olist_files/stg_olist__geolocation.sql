-- One row per zip code prefix. The raw table has about 1M rows for 19k prefixes, so this model
-- reduces it here, in staging, so nothing can join to the many-row version by mistake.
WITH latest_load AS (
    -- Only the rows of the most recent load of the file.
    SELECT *
    FROM {{ source('olist_files', 'geolocation') }}
    QUALIFY _loaded_at = MAX(_loaded_at) OVER ()
),

typed AS (
    SELECT DISTINCT
        geolocation_zip_code_prefix AS zip_code_prefix,
        geolocation_lat::FLOAT AS latitude,
        geolocation_lng::FLOAT AS longitude,
        geolocation_city AS city,
        geolocation_state AS state,
        _loaded_at AS loaded_at,
        -- A few points are outside Brazil (bad geocoding); they are left out of the averages.
        COALESCE(latitude BETWEEN -34 AND 6 AND longitude BETWEEN -74 AND -34, FALSE) AS is_in_brazil
    FROM latest_load
)

SELECT
    zip_code_prefix,
    -- Rounded (6 decimals = about 10 cm): AVG over FLOAT adds the rows in a varying order, so its last
    -- digits would change on every run, and with them the dimensions.
    ROUND(AVG(IFF(is_in_brazil, latitude, NULL)), 6) AS latitude,
    ROUND(AVG(IFF(is_in_brazil, longitude, NULL)), 6) AS longitude,
    -- MODE = the most frequent value.
    MODE(city) AS city,
    MODE(state) AS state,
    COUNT(*) AS distinct_points,
    MAX(loaded_at) AS loaded_at
FROM typed
GROUP BY zip_code_prefix
