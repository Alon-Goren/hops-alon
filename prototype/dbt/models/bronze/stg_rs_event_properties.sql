-- Event-specific properties from RudderStack's per-event tables, in one shape.
-- Redelivered copies are still here: Silver (product_events) removes them.
{% set tables = {
    'document_created':   {'object_id': 'object_id', 'creation_source': 'creation_source'},
    'table_created':      {'object_id': 'object_id', 'creation_source': 'creation_source'},
    'app_created':        {'object_id': 'object_id', 'creation_source': 'creation_source'},
    'automation_created': {'object_id': 'object_id', 'creation_source': 'creation_source'},
    'automation_run':     {'object_id': 'automation_id', 'automation_trigger': '"trigger"'},
    'connection_added':   {'connector_name': 'connector_name'},
    'checkout_started':   {'plan': 'plan'},
} %}
{% set cols = ['object_id', 'creation_source', 'automation_trigger', 'connector_name', 'plan'] %}

{% for table, mapping in tables.items() %}
select
    id as message_id,
    uuid_ts as loaded_at,
    {% for c in cols %}{{ mapping.get(c, 'cast(null as varchar)') }} as {{ c }}{{ ',' if not loop.last }}
    {% endfor %}
from {{ source('rudderstack', table) }}
{% if not loop.last %}union all{% endif %}
{% endfor %}
