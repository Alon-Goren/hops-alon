select id as invoice_id, customer_id as stripe_customer_id, subscription_id, billing_reason,
       amount_paid, status, created as created_at, paid_at, _synced_at as loaded_at
from {{ source('stripe', 'invoices') }}
