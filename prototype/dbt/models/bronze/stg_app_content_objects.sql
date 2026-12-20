-- Documents, tables, apps and automations: the production DB's record of what was created, where and by whom.
{% for table, kind in [('documents', 'document'), ('data_tables', 'table'), ('apps', 'app'), ('automations', 'automation')] %}
select '{{ kind }}' as object_type, * from (
    {{ cdc_current(source('app_cdc', table), 'id',
       ['id as object_id', 'workspace_id', 'created_by_user_id', 'created_at', 'creation_source', 'deleted_at']) }}
)
{% if not loop.last %}union all{% endif %}
{% endfor %}
