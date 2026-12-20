-- Grain: one row per self-serve workspace (signup -> first key action -> paid). DESIGN §5.3.
with cohort as (
    select *
    from {{ ref('dim_workspaces') }}
    where is_self_serve_signup
      and not is_internal
      and created_at >= cast('{{ var("analysis_start") }}' as timestamp)
),
key_actions as (
    select e.workspace_id, min(e.event_at) as first_key_action_at
    from {{ ref('product_events') }} e
    join cohort c on c.workspace_id = e.workspace_id and e.event_at >= c.created_at
    where e.is_key_action   -- event_catalogue seed, owned by Product
    group by 1
),
paid as (  -- Stripe is the source of truth for "paid"
    select c.workspace_id, i.paid_at as first_paid_at, coalesce(s.plan, 'unknown') as first_paid_plan,
           cast(s.amount as double) / 100 as first_paid_monthly_price_usd
    from {{ ref('stg_stripe_invoices') }} i
    join {{ ref('stg_stripe_customers') }} c using (stripe_customer_id)
    left join {{ ref('stg_stripe_subscriptions') }} s on s.subscription_id = i.subscription_id
    where i.status = 'paid'
      and i.amount_paid > 0
      {% if not var('count_credit_purchases_as_paid') %}and i.billing_reason <> 'manual'{% endif %}
      and c.workspace_id is not null
    qualify row_number() over (partition by c.workspace_id order by i.paid_at, i.invoice_id) = 1
),
first_touch as (  -- signup source: first page the creator saw, stitched through the identity map
    select im.user_id, pg.utm_source
    from {{ ref('stg_rs_pages') }} pg
    join {{ ref('identity_map') }} im
      on im.anonymous_id = pg.anonymous_id
     and (im.valid_to is null or pg.viewed_at < im.valid_to)   -- shared device: stop at the second person
    qualify row_number() over (partition by im.user_id order by pg.viewed_at) = 1
),
as_of as (
    -- paid maturity also waits for Stripe: if billing is stale, a cohort must not look complete
    select e.data_as_of, least(e.data_as_of, i.synced_at) as paid_as_of
    from (select max(event_at) as data_as_of from {{ ref('product_events') }}) e
    cross join (select max(loaded_at) as synced_at from {{ ref('stg_stripe_invoices') }}) i
)
select
    c.workspace_id,
    c.created_at                                            as signup_at,
    {{ iso_week_start('c.created_at') }}                     as cohort_week,
    k.first_key_action_at,
    coalesce(k.first_key_action_at <= c.created_at + interval {{ var('key_action_window_days') }} day, false) as did_key_action,
    p.first_paid_at,
    p.first_paid_plan,
    p.first_paid_monthly_price_usd,
    coalesce(
        k.first_key_action_at <= c.created_at + interval {{ var('key_action_window_days') }} day
        and p.first_paid_at >= k.first_key_action_at
        and p.first_paid_at <= c.created_at + interval {{ var('paid_window_days') }} day,
        false)                                              as did_pay,
    -- maturity is decided per cohort WEEK so a filter never keeps only part of a cohort
    {{ iso_week_start('c.created_at') }} + interval {{ var('key_action_window_days') + 7 }} day <= a.data_as_of as is_key_action_mature,
    {{ iso_week_start('c.created_at') }} + interval {{ var('paid_window_days') + 7 }} day <= a.paid_as_of      as is_paid_mature,
    case when ft.user_id is null then 'unattributed' else coalesce(ft.utm_source, 'direct') end as signup_source,
    a.data_as_of
from cohort c
cross join as_of a
left join key_actions k using (workspace_id)
left join paid p using (workspace_id)
left join first_touch ft on ft.user_id = c.created_by_user_id
