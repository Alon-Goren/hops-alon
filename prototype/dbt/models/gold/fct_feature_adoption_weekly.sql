-- Grain: workspace x feature x week, for workspaces active that week. DESIGN §5.4.
-- Eligible = active that week AND had access (flag on at any point in the week, or feature not gated).
with active_weeks as (
    select distinct workspace_id, {{ iso_week_start('activity_date') }} as week_start
    from {{ ref('fct_user_activity_daily') }}
    where workspace_id <> 'unknown'
),
features as (  -- feature list and gating flags: feature_catalogue seed (owned by Product)
    select feature_key, flag_key from {{ ref('feature_catalogue') }}
),
grid as (
    select w.workspace_id, w.week_start, f.feature_key, f.flag_key
    from active_weeks w cross join features f
),
access as (
    select g.workspace_id, g.week_start, g.feature_key, true as has_flag_access
    from grid g
    join {{ ref('flag_access_history') }} a
      on a.flag_key = g.flag_key
     and a.workspace_id = g.workspace_id
     and a.variant = 'on'
     and a.valid_from < g.week_start + interval 7 day
     and (a.valid_to is null or a.valid_to > g.week_start)
    group by 1, 2, 3
),
usage as (
    select distinct workspace_id, {{ iso_week_start('event_at') }} as week_start, feature_key
    from {{ ref('product_events') }}
    where feature_key is not null and not is_internal
)
select
    {{ dbt.hash(dbt.concat(["g.workspace_id", "'|'", "g.feature_key", "'|'", "cast(g.week_start as " ~ dbt.type_string() ~ ")"])) }} as adoption_id,
    g.week_start,
    g.workspace_id,
    g.feature_key,
    g.flag_key,
    g.flag_key is null or coalesce(ac.has_flag_access, false) as is_eligible,
    u.workspace_id is not null                                as has_usage,
    (g.flag_key is null or coalesce(ac.has_flag_access, false)) and u.workspace_id is not null as is_adopted,
    case when p.plan is null then 0 else p.monthly_price_usd end as workspace_monthly_price_usd,
    coalesce(p.plan, 'pay_as_you_go')        as workspace_plan   -- plan as of the start of the week (point-in-time, so it stays on the fact)
from grid g
left join access ac using (workspace_id, week_start, feature_key)
left join usage u using (workspace_id, week_start, feature_key)
left join {{ ref('workspace_plan_history') }} p
    on p.workspace_id = g.workspace_id
   and p.valid_from <= g.week_start
   and (p.valid_to is null or p.valid_to > g.week_start)
