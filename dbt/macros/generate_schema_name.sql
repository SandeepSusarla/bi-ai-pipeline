{#
    dbt's default puts a model with +schema: STAGING into <target schema>_STAGING.
    This project's schemas already exist with fixed names (infra/snowflake/03), so use the
    custom name exactly. Trade-off: there are no per-developer schemas.
    Docs: https://docs.getdbt.com/docs/build/custom-schemas
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim | upper }}
    {%- endif -%}
{%- endmacro %}
