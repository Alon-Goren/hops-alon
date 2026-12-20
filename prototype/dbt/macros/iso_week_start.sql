{# ISO week (Monday start). #}
{% macro iso_week_start(col) -%}
    cast(date_trunc('week', {{ col }}) as date)
{%- endmacro %}
