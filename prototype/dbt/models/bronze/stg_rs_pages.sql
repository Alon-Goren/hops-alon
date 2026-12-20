-- May contain redelivered copies: count distinct message_id, never rows.
select
    id           as message_id,
    anonymous_id,
    user_id,
    "timestamp"  as viewed_at,
    url,
    path,
    context_workspace_id    as workspace_id,
    nullif(context_campaign_source, '') as utm_source,
    nullif(context_campaign_medium, '') as utm_medium,
    nullif(context_campaign_name, '')   as utm_campaign
from {{ source('rudderstack', 'pages') }}
