{{ config(severity='warn', meta={'owner': 'revops_finance',
   'affects': ['paid_workspaces', 'key_action_to_paid_rate', 'signup_to_paid_rate'],
   'runbook': 'Set metadata.workspace_id on the Stripe customer.'}) }}
-- Stripe customers that cannot be tied to a workspace (missing metadata_workspace_id). Their payments are missing
-- from the funnel, and their workspace is reported as plan 'pay_as_you_go': from the workspace side the gap is invisible,
-- so this test is the only signal.
select c.stripe_customer_id
from {{ ref('stg_stripe_customers') }} c
where c.workspace_id is null
