{#
    The secret mixed into the partner product's delivery_key. It comes from .env, never the repo.
    Without it, anyone holding the public Olist files could hash every order_id and match the keys.
    An empty or short salt stops the build instead of publishing guessable keys.
#}
{% macro partner_hash_salt() -%}
    {%- set salt = env_var('PARTNER_HASH_SALT') -%}
    {%- if salt | length < 32 -%}
        {{ exceptions.raise_compiler_error("PARTNER_HASH_SALT must have 32 or more characters. See .env.example.") }}
    {%- endif -%}
    {{ salt }}
{%- endmacro %}
