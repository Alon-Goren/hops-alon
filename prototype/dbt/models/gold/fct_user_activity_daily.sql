-- Grain: user x workspace x day with at least one active action (definition in silver.product_events).
-- workspace_id is 'unknown' for the few events where instrumentation missed it: they still count for WAU (user-level).
with activity as (
    select
        user_id,
        coalesce(workspace_id, 'unknown') as workspace_id,
        cast(event_at as date)            as activity_date,
        count(*)                          as active_actions
    from {{ ref('product_events') }}
    where is_active_action
    group by 1, 2, 3
)
select
    {{ dbt.hash(dbt.concat(["a.user_id", "'|'", "a.workspace_id", "'|'", "cast(a.activity_date as " ~ dbt.type_string() ~ ")"])) }} as activity_id,
    a.user_id,
    a.workspace_id,
    a.activity_date,
    a.active_actions,
    case when a.workspace_id = 'unknown' then 'unknown' else coalesce(p.plan, 'pay_as_you_go') end as workspace_plan  -- plan as of that day (point-in-time, so it stays on the fact)
from activity a
left join {{ ref('workspace_plan_history') }} p
    on p.workspace_id = a.workspace_id
   and p.valid_from < a.activity_date + interval 1 day
   and (p.valid_to is null or p.valid_to >= a.activity_date + interval 1 day)
