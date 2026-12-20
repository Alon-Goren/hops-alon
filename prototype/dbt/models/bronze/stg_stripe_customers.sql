select id as stripe_customer_id, nullif(metadata_workspace_id, '') as workspace_id, created as created_at
from {{ source('stripe', 'customers') }}
