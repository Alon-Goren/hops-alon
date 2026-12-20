{{ config(severity='warn', meta={'owner': 'analytics_engineering',
   'runbook': 'Check event volume and source freshness first. If both are fine, ask the metric owner whether the move is real.'}) }}
-- A headline metric moved more than 30% week over week in the latest complete week.
select metric, week_start, value, previous_value, round(change_wow, 2) as change_wow
from {{ ref('mon_metric_guardrails') }}
where week_start = (select max(week_start) from {{ ref('mon_metric_guardrails') }})
  and abs(change_wow) > 0.3
