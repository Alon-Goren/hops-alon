{{ cdc_current(source('app_cdc', 'users'), 'user_id',
   ['user_id', 'email', 'created_at', 'coalesce(is_internal, false) as is_internal']) }}
