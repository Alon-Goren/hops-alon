select id as subscription_id, customer_id as stripe_customer_id, status, plan, amount, created as started_at,
       canceled_at, ended_at
from {{ source('stripe', 'subscriptions') }}
