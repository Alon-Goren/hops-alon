{# "Now" for freshness checks. The synthetic data ends on a fixed date, so the prototype pins it; production leaves the var empty. #}
{% macro monitoring_now() -%}
    {% if var('monitoring_now', none) %}cast('{{ var("monitoring_now") }}' as timestamp){% else %}cast(current_timestamp as timestamp){% endif %}
{%- endmacro %}
