-- One row per calendar day from calendar_start to calendar_end (dbt_project.yml vars).
WITH calendar AS (
    {{ calendar_days(var('calendar_start'), var('calendar_end')) }}
)

SELECT
    date_day,
    YEAR(date_day) AS year_number,
    QUARTER(date_day) AS quarter_number,
    MONTH(date_day) AS month_number,
    MONTHNAME(date_day) AS month_name,
    DATE_TRUNC(MONTH, date_day) AS month_start_date,
    WEEKISO(date_day) AS iso_week_number,
    DAYOFWEEKISO(date_day) AS iso_day_of_week,
    DAYNAME(date_day) AS day_name,
    DAYOFWEEKISO(date_day) IN (6, 7) AS is_weekend
FROM calendar
