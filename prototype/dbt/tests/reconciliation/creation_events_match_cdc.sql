-- Works in production too: creation events against the production DB, per object type, within 1%.
-- The gap is lost (or invented) events.
with events as (
    select replace(event_name, '_created', '') as object_type, count(distinct object_id) as n
    from {{ ref('product_events') }}
    where event_name in ('document_created', 'table_created', 'app_created', 'automation_created')
    group by 1
),
db as (
    select object_type, count(*) as n
    from {{ ref('stg_app_content_objects') }}
    where created_at >= cast('{{ var("analysis_start") }}' as timestamp)
    group by 1
)
select db.object_type, db.n as in_database, coalesce(events.n, 0) as in_events
from db left join events using (object_type)
where abs(coalesce(events.n, 0) - db.n) > db.n * 0.01
