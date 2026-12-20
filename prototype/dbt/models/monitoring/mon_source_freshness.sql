-- One row per source: how stale is it, against the thresholds declared in sources.yml (read from the dbt graph,
-- so they are written once). `data_as_of` is what agents quote; a metric is as fresh as its stalest source.
-- Why not only `dbt source freshness`: agents need the result as a table, and the synthetic data needs a fixed "now".
-- The refs below make it run after Gold: if Gold fails and keeps yesterday's rows, data_as_of keeps yesterday's value too.
-- depends_on: {{ ref('fct_user_activity_daily') }}, {{ ref('fct_signup_funnel') }}, {{ ref('fct_feature_adoption_weekly') }}
{% set hours = {'minute': 1/60, 'hour': 1, 'day': 24} %}
{% set rules = {} %}
{% if execute %}
  {% for s in graph.sources.values() if s.freshness and s.freshness.warn_after and s.freshness.warn_after.count %}
    {% set w, e = s.freshness.warn_after, s.freshness.error_after %}
    {% do rules.update({s.source_name: {
        'owner': s.source_meta.owner,
        'warn': w.count * hours[w.period],
        'error': (e.count * hours[e.period]) if e and e.count else none}}) %}
  {% endfor %}
{% endif %}

with loads as (
    select 'rudderstack' as source_name, max(uuid_ts) as last_loaded_at, max("timestamp") as data_as_of
    from {{ source('rudderstack', 'tracks') }}
    union all
    -- several tables: one quiet table does not mean that replication stopped
    select 'app_cdc', max(ts), max(ts) from (
        select max(_cdc_ingested_at) as ts from {{ source('app_cdc', 'users') }}
        union all select max(_cdc_ingested_at) from {{ source('app_cdc', 'workspaces') }}
        union all select max(_cdc_ingested_at) from {{ source('app_cdc', 'documents') }}
    )
    union all
    select 'stripe', max(_synced_at), max(_synced_at) from {{ source('stripe', 'invoices') }}
    union all
    select 'crm', max(_synced_at), max(_synced_at) from {{ source('crm', 'companies') }}
),
rules as (
    {% for name, r in rules.items() %}
    select '{{ name }}' as source_name, '{{ r.owner }}' as owner, {{ r.warn }} as warn_after_hours,
           {{ r.error if r.error is not none else 'null' }} as error_after_hours
    {% if not loop.last %}union all{% endif %}
    {% else %}
    select '' as source_name, '' as owner, 0 as warn_after_hours, 0 as error_after_hours
    {% endfor %}
),
aged as (
    select l.*, r.owner, r.warn_after_hours, r.error_after_hours,
           round(date_diff('minute', l.last_loaded_at, {{ monitoring_now() }}) / 60.0, 1) as hours_stale
    from loads l
    left join rules r using (source_name)
)
select
    *,
    case
        when hours_stale > error_after_hours then 'error'
        when hours_stale > warn_after_hours then 'warn'
        else 'ok'
    end as status
from aged
