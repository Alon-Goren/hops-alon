-- May contain redelivered copies; identity_map aggregates them away.
select
    id           as message_id,
    anonymous_id,
    user_id,
    "timestamp"  as identified_at,
    context_traits_email as email   -- PII: Silver only, never Gold
from {{ source('rudderstack', 'identifies') }}
