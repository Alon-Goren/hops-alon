-- Feature adoption may be slightly LOW: ~0.5% of non-creation events arrive without workspace_id and
-- cannot be attributed (creation events are backfilled from CDC). Allow up to 1% under, never over.
with model as (
    select week_start, feature_key,
           count(*) filter (where is_eligible) as eligible,
           count(*) filter (where is_adopted) as adopted
    from {{ ref('fct_feature_adoption_weekly') }}
    group by 1, 2
)
select g.*, m.eligible, m.adopted
from {{ source('ground_truth', 'feature_adoption_weekly') }} g
left join model m on m.week_start = cast(g.week_start as date) and m.feature_key = g.feature_key
where m.adopted > g.adopting_workspaces
   or m.eligible > g.eligible_workspaces
   or m.adopted < g.adopting_workspaces * 0.99 - 1
   or m.eligible < g.eligible_workspaces * 0.99 - 1
