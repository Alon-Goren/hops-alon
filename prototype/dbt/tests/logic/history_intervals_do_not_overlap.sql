-- Plan and flag history: at most one interval per workspace (and flag) at any time. An overlap would duplicate fact rows.
with intervals as (
    select 'plan' as history, workspace_id, valid_from, valid_to from {{ ref('workspace_plan_history') }}
    union all
    select 'flag:' || flag_key, workspace_id, valid_from, valid_to from {{ ref('flag_access_history') }}
),
ordered as (
    select *, lead(valid_from) over (partition by history, workspace_id order by valid_from) as next_from from intervals
)
select * from ordered
where (next_from is not null and (valid_to is null or valid_to > next_from)) or valid_to <= valid_from
