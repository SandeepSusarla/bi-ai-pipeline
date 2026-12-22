{#
    Overrides the dbt-snowflake macro of the same name, which writes the column list of
    CREATE VIEW v ("COL" COMMENT ...) for views with persist_docs. This copy also adds
    WITH MASKING POLICY for a column whose YAML has config.meta.masking_policy.

    Why not a post-hook with ALTER VIEW: CREATE OR REPLACE drops the mask, so between the two
    statements the column would be readable. Here view and mask appear in one atomic statement.
    tests/assert_partner_policies_attached.sql fails if a dbt upgrade ever stops calling this.
    Docs: https://docs.snowflake.com/en/sql-reference/sql/create-view
#}
{% macro get_persist_docs_column_list(model_columns, query_columns) %}
(
{% for column_name in query_columns %}
    {%- set column = model_columns.get(column_name | lower, {}) %}
    {%- set masking_policy = column.get('config', {}).get('meta', {}).get('masking_policy') %}
    {{ adapter.quote(column_name) }}{% if masking_policy %} WITH MASKING POLICY {{ masking_policy }}{% endif %} COMMENT $${{ column.get('description', '') | replace('$', '[$]') }}$$
    {{- ", " if not loop.last else "" }}
{% endfor %}
)
{% endmacro %}
