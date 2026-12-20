-- Plan intervals per workspace from Stripe subscriptions: at most one plan at any time. No interval = 'pay_as_you_go' downstream.
-- A scheduled cancellation (canceled_at set, ended_at empty) keeps the plan until it really ends.
-- If subscriptions overlap (an upgrade before the old one ends, two customers), the most recently started one wins.
with subscriptions as (
    select c.workspace_id, s.subscription_id, s.plan, s.amount, s.started_at, s.ended_at
    from {{ ref('stg_stripe_subscriptions') }} s
    join {{ ref('stg_stripe_customers') }} c using (stripe_customer_id)
    where c.workspace_id is not null
      and s.status not in ('incomplete', 'incomplete_expired')   -- never became active
)
select
    workspace_id,
    plan,
    cast(amount as double) / 100 as monthly_price_usd,
    started_at as valid_from,
    least(ended_at, lead(started_at) over (partition by workspace_id order by started_at, subscription_id)) as valid_to
from subscriptions
-- two subscriptions started at the same instant: keep the last, not a zero-length interval
qualify valid_to is null or valid_to > valid_from
