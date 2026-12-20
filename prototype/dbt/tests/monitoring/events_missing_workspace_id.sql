{{ config(severity='warn', meta={'owner': 'product_engineering',
   'affects': ['active_workspaces', 'adopting_workspaces', 'eligible_workspaces', 'feature_adoption_rate', 'key_action_workspaces', 'signup_to_key_action_rate'],
   'runbook': 'The SDK wrapper must set workspace_id. Feature adoption and the funnel undercount until it is fixed; WAU does not.'}) }}
-- Coverage target: at least 99.5% of active events carry workspace_id (DESIGN §5.5).
-- Warn, not error: an error would also hold back WAU, which does not need workspace_id.
-- Also checked per day for the last 7 days (2% limit), because a fresh regression disappears in the all-time average.
with days as (
    select event_date, avg(case when workspace_id is null then 1.0 else 0 end) as share
    from {{ ref('product_events') }} where is_active_action group by 1
),
overall as (
    select avg(case when workspace_id is null then 1.0 else 0 end) as share
    from {{ ref('product_events') }} where is_active_action
)
select 'all time' as period, round(share, 4) as missing_share from overall where share > 0.005
union all
select cast(event_date as varchar), round(share, 4) from days
where share > 0.02 and event_date > (select max(event_date) from days) - 7
