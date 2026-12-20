{{ config(severity='warn', meta={'owner': 'product',
   'affects': ['paid_workspaces', 'key_action_to_paid_rate', 'signup_to_paid_rate'],
   'runbook': 'Not a data bug. If this grows, people buy before they try the product: revisit the key-action definition.'}) }}
-- Workspaces that paid within the window but are NOT counted as paid, because they paid before (or without) the key
-- action. The funnel counts steps in order; this shows how much revenue that rule leaves out.
select workspace_id, signup_at, first_key_action_at, first_paid_at
from {{ ref('fct_signup_funnel') }}
where first_paid_at <= signup_at + interval {{ var('paid_window_days') }} day
  and not did_pay
