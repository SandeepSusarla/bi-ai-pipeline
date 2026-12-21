SELECT
    rate_date,
    base AS base_currency,
    quote AS quote_currency,
    rate AS brl_to_usd_rate,
    TO_TIMESTAMP_LTZ(SPLIT_PART(_dlt_load_id, '.', 1)::NUMBER) AS loaded_at
FROM {{ source('fx', 'daily_rates') }}
WHERE base = 'BRL' AND quote = 'USD'
