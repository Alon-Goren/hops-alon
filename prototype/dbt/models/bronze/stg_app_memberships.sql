{{ cdc_current(source('app_cdc', 'memberships'), 'membership_id',
   ['membership_id', 'workspace_id', 'user_id', 'role', 'joined_at', 'invited_by_user_id', 'removed_at']) }}
