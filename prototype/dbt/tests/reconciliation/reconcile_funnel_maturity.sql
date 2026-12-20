-- Maturity flags must be constant within a cohort week and agree with the ground truth.
select f.cohort_week
from {{ ref('fct_signup_funnel') }} f
join {{ source('ground_truth', 'funnel_cohorts') }} g on cast(g.cohort_week as date) = f.cohort_week
group by f.cohort_week, g.key_action_mature, g.paid_mature
having count(distinct is_paid_mature) > 1
    or count(distinct is_key_action_mature) > 1
    or bool_and(is_paid_mature) <> g.paid_mature
    or bool_and(is_key_action_mature) <> g.key_action_mature
