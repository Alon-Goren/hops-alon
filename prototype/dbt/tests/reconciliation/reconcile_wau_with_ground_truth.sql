-- WAU must match the generator's ground truth exactly (user-level: missing workspace_id does not matter).
with model as (
    select {{ iso_week_start('activity_date') }} as week_start, count(distinct user_id) as wau
    from {{ ref('fct_user_activity_daily') }}
    group by 1
)
select g.week_start, g.wau as expected, m.wau as actual
from {{ source('ground_truth', 'wau_weekly') }} g
left join model m on m.week_start = cast(g.week_start as date)
where m.wau is distinct from g.wau
