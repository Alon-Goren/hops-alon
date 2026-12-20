{{ cdc_current(source('app_cdc', 'workspaces'), 'workspace_id',
   ['workspace_id', 'name', 'created_at', 'created_by_user_id', 'coalesce(is_internal, false) as is_internal', 'deleted_at']) }}
