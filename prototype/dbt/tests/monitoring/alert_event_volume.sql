{{ config(severity='warn', meta={'owner': 'product_engineering',
   'affects': ['weekly_active_users', 'active_workspaces', 'feature_adoption_rate', 'signup_to_key_action_rate'],
   'runbook': 'Look for a release that day that renamed or removed the event. Fix the event, or map the new name in Bronze, then backfill.'}) }}
-- Latest day: a high-volume event moved more than 50% against its baseline, or any regular event dropped to zero.
select event_key, event_date, events, round(baseline_events) as baseline_events, round(change_vs_baseline, 2) as change_vs_baseline
from {{ ref('mon_event_volume_daily') }}
where event_date = (select max(event_date) from {{ ref('mon_event_volume_daily') }})
  and baseline_weeks >= 3
  and ((baseline_events >= 100 and abs(change_vs_baseline) > 0.5) or (baseline_events >= 10 and events = 0))
