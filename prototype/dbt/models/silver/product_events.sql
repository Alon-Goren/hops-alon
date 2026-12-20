{#
  The atomic product events table: one row per deduplicated product event.
  Business meaning (is_active_action, is_key_action, feature_key) comes from the event_catalogue seed, owned by Product.
  Only the event_key derivation lives here: it turns property conditions into keys the seed can list
  (e.g. automation_run split by trigger).

  Incremental by whole days (delete + insert). Each run rebuilds every event_date from `window_start` on:
  it re-reads ALL copies of those days' events and dedups them together, so a copy that arrives a day or two
  after the first one is still removed.
#}
{{ config(
    materialized = 'incremental',
    incremental_strategy = 'delete+insert',
    unique_key = 'event_date',
    on_schema_change = 'append_new_columns'
) }}
{% set window_start = events_window_start() %}

with tracks as (
    select * from {{ ref('stg_rs_tracks') }}
    {% if window_start %}
    where cast(event_at as date) >= cast('{{ window_start }}' as date)
      and loaded_at >= cast('{{ window_start }}' as timestamp)   -- nothing loads before it happens: limits the Raw scan
    {% endif %}
    qualify row_number() over (partition by message_id order by loaded_at) = 1
),

props as (
    select * from {{ ref('stg_rs_event_properties') }}
    {% if window_start %}
    where loaded_at >= cast('{{ window_start }}' as timestamp)
    {% endif %}
    qualify row_number() over (partition by message_id order by loaded_at) = 1
),

objects as (
    select object_type, object_id, workspace_id from {{ ref('stg_app_content_objects') }}
),

enriched as (
    select
        t.message_id,
        t.event_at,
        cast(t.event_at as date) as event_date,
        t.loaded_at,
        t.library,
        t.event_name,
        case
            when t.event_name = 'automation_run' then 'automation_run_' || coalesce(p.automation_trigger, 'unknown')
            else t.event_name
        end as event_key,
        t.user_id,
        t.anonymous_id,
        -- CDC backstop: creation events missing workspace_id get it from the content table
        coalesce(t.workspace_id, o.workspace_id) as workspace_id,
        t.workspace_id is null and o.workspace_id is not null as workspace_id_from_cdc,
        p.object_id,
        p.creation_source,
        p.connector_name,
        p.plan,
        t.flags_json
    from tracks t
    left join props p using (message_id)
    left join objects o on o.object_id = p.object_id and t.event_name = o.object_type || '_created'
),

flagged as (
    select
        e.*,
        coalesce(u.is_internal, false) or coalesce(u.email like '%@hops.ai', false) or coalesce(w.is_internal, false) as is_internal
    from enriched e
    left join {{ ref('stg_app_users') }} u using (user_id)
    left join {{ ref('stg_app_workspaces') }} w using (workspace_id)
)

select
    f.*,
    coalesce(c.is_active_action, false) and not f.is_internal as is_active_action,
    coalesce(c.is_key_action, false) and not f.is_internal as is_key_action,
    c.feature_key,
    c.event_key is not null as is_classified
from flagged f
left join {{ ref('event_catalogue') }} c using (event_key)
