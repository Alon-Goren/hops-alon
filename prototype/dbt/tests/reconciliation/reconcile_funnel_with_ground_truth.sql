-- Funnel counts per cohort week must match the ground truth exactly.
with model as (
    select cohort_week,
           count(*) as workspaces,
           count(*) filter (where did_key_action) as key_action_7d,
           count(*) filter (where did_pay) as paid_30d
    from {{ ref('fct_signup_funnel') }}
    group by 1
)
select g.*, m.workspaces as m_workspaces, m.key_action_7d as m_key, m.paid_30d as m_paid
from {{ source('ground_truth', 'funnel_cohorts') }} g
full join model m on m.cohort_week = cast(g.cohort_week as date)
where m.workspaces is distinct from g.workspaces
   or m.key_action_7d is distinct from g.key_action_7d
   or m.paid_30d is distinct from g.paid_30d
