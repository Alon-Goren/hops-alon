select
    company_id,
    nullif(workspace_id, '') as workspace_id,
    employee_count,
    industry,
    lifecycle_stage
from {{ source('crm', 'companies') }}
