-- Rename and type only. Redelivered copies of a message are still here: Silver (product_events) removes them.
select
    id                                   as message_id,
    anonymous_id,
    user_id,
    event                                as event_name,
    "timestamp"                          as event_at,       -- skew-corrected event time
    uuid_ts                              as loaded_at,
    case when context_library_name like 'rudder-sdk-node%' then 'server' else 'web' end as library,
    context_workspace_id                 as workspace_id,
    context_flags                        as flags_json
from {{ source('rudderstack', 'tracks') }}
