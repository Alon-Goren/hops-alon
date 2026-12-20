{#
  Current state of a table landed by CDC in append-only mode:
  latest change per key, dropping keys whose latest change is a DELETE.
#}
{% macro cdc_current(relation, key, columns) -%}
select {{ columns | join(', ') }}
from (
    select *,
        row_number() over (
            partition by {{ key }}
            order by _cdc_source_ts desc, _cdc_ingested_at desc
        ) as _rn
    from {{ relation }}
)
where _rn = 1 and _cdc_change_type <> 'DELETE'
{%- endmacro %}
