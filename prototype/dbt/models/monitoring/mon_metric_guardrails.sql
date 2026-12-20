-- Headline metrics per COMPLETE week, with the week-over-week change. A large move is usually a pipeline bug.
-- A cheap sanity check next to the pipeline, not a second definition: agents and BI never read it.
with as_of as (
    select max(event_date) + 1 as complete_until from {{ ref('product_events') }}
),
weekly as (
    select 'weekly_active_users' as metric, {{ iso_week_start('activity_date') }} as week_start, count(distinct user_id) as value
    from {{ ref('fct_user_activity_daily') }} group by 1, 2
    union all
    select 'signups', cohort_week, count(*) from {{ ref('fct_signup_funnel') }} group by 1, 2
)
select
    w.metric,
    w.week_start,
    w.value,
    lag(w.value) over (partition by w.metric order by w.week_start) as previous_value,
    w.value * 1.0 / lag(w.value) over (partition by w.metric order by w.week_start) - 1 as change_wow
from weekly w
cross join as_of a
where w.week_start + 7 <= a.complete_until
