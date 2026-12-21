{#
    One row per day, date_day, from start_date to end_date inclusive.
    GENERATOR's ROWCOUNT must be a literal number (not even DATEDIFF of two constants), so it
    makes 20,000 rows (about 55 years) and the WHERE keeps the days wanted. ROW_NUMBER numbers
    the rows without gaps; SEQ4 alone may have gaps.
#}
{% macro calendar_days(start_date, end_date) -%}
    SELECT date_day
    FROM (
        SELECT DATEADD(DAY, ROW_NUMBER() OVER (ORDER BY SEQ4()) - 1, '{{ start_date }}'::DATE) AS date_day
        FROM TABLE(GENERATOR(ROWCOUNT => 20000))
    )
    WHERE date_day <= '{{ end_date }}'::DATE
{%- endmacro %}
