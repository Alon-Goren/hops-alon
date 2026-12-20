-- Every change to a flag's targeting (CDC history, not current state): input to flag_access_history.
select
    flag_key,
    workspace_id,
    variant,
    _cdc_change_type as change_type,
    _cdc_source_ts   as changed_at
from {{ source('app_cdc', 'feature_flag_targets') }}
