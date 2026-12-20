-- One row per workspace (the account entity), with its links to billing and CRM.
with creators as (
    select user_id, created_at as user_created_at from {{ ref('stg_app_users') }}
),
members as (
    select workspace_id, count(*) as member_count
    from {{ ref('stg_app_memberships') }}
    where removed_at is null
    group by 1
),
stripe as (
    select workspace_id, min(stripe_customer_id) as stripe_customer_id
    from {{ ref('stg_stripe_customers') }}
    where workspace_id is not null
    group by 1
),
current_plan as (
    select workspace_id, plan, monthly_price_usd
    from {{ ref('workspace_plan_history') }}
    where valid_to is null
    qualify row_number() over (partition by workspace_id order by valid_from desc) = 1
),
crm as (
    select
        workspace_id,
        industry,
        case
            when employee_count is null then 'unknown'
            when employee_count <= 10 then '1-10'
            when employee_count <= 50 then '11-50'
            when employee_count <= 200 then '51-200'
            else '201+'
        end as company_size_band
    from {{ ref('stg_crm_companies') }}
    where workspace_id is not null
    qualify row_number() over (partition by workspace_id order by company_id) = 1
)
select
    w.workspace_id,
    w.created_at,
    w.created_by_user_id,
    w.is_internal,
    w.deleted_at,
    -- self-serve signup: the workspace was created by a brand-new user (not an existing user making a second workspace)
    w.created_at between c.user_created_at and c.user_created_at + interval 10 minute as is_self_serve_signup,
    coalesce(m.member_count, 0)            as member_count,
    s.stripe_customer_id,
    coalesce(p.plan, 'pay_as_you_go')      as current_plan,
    case when p.plan is null then 0 else p.monthly_price_usd end as current_monthly_price_usd,
    coalesce(crm.company_size_band, 'unknown') as company_size_band,
    coalesce(crm.industry, 'unknown')      as industry
from {{ ref('stg_app_workspaces') }} w
left join creators c on c.user_id = w.created_by_user_id
left join members m using (workspace_id)
left join stripe s using (workspace_id)
left join current_plan p using (workspace_id)
left join crm using (workspace_id)

union all
-- 'unknown' member: events without workspace_id keep one explicit bucket in every slice instead of a NULL
select 'unknown', null, null, false, null, false, 0, null, 'unknown', null, 'unknown', 'unknown'
