-- One BRL->USD rate for every calendar day: the latest published rate on or before that day.
-- ECB publishes none on weekends and holidays, so Saturday and Sunday get Friday's rate.
--
-- ASOF JOIN finds, for each left row, the one right row with the closest rate_date that still
-- meets MATCH_CONDITION. Docs: https://docs.snowflake.com/en/sql-reference/constructs/asof-join
WITH rates AS (
    SELECT * FROM {{ ref('stg_fx__daily_rates') }}
),

rate_range AS (
    SELECT
        MIN(rate_date) AS first_rate_date,
        MAX(rate_date) AS last_rate_date
    FROM rates
),

-- Days before the first rate have nothing to carry forward; days after the last rate would repeat
-- it forever. So the calendar runs from the first to the last rate.
calendar AS (
    SELECT all_days.date_day
    FROM ({{ calendar_days(var('calendar_start'), var('calendar_end')) }}) AS all_days
    INNER JOIN rate_range
        ON all_days.date_day BETWEEN rate_range.first_rate_date AND rate_range.last_rate_date
)

SELECT
    calendar.date_day,
    rates.rate_date,
    rates.brl_to_usd_rate,
    calendar.date_day <> rates.rate_date AS is_carried_forward
FROM calendar
-- The linter does not yet read MATCH_CONDITION as a join condition, hence the noqa.
ASOF JOIN rates MATCH_CONDITION(calendar.date_day >= rates.rate_date)  -- noqa: AM08
