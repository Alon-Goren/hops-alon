-- Who had which flag, and when: one row per (flag, workspace, variant) interval, built from CDC change history.
with changes as (
    select flag_key, workspace_id, variant, change_type, changed_at
    from {{ ref('stg_app_feature_flag_targets') }}
)
select
    flag_key,
    workspace_id,
    case when change_type = 'DELETE' then 'off' else variant end as variant,
    changed_at as valid_from,
    lead(changed_at) over (partition by flag_key, workspace_id order by changed_at) as valid_to
from changes
