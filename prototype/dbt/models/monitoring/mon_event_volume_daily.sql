-- Event count per event and day against the average of the same weekday in the previous 4 weeks.
-- Built on a full event x day grid, so an event that stops arriving shows up as 0 instead of as a missing row.
with days as (
    select distinct event_date from {{ ref('product_events') }}
),
counts as (
    select event_key, event_date, count(*) as events
    from {{ ref('product_events') }}
    group by 1, 2
),
grid as (
    select c.event_key, d.event_date, coalesce(n.events, 0) as events
    from {{ ref('event_catalogue') }} c
    cross join days d
    left join counts n on n.event_key = c.event_key and n.event_date = d.event_date
)
select
    cur.event_key,
    cur.event_date,
    cur.events,
    avg(prev.events)                                    as baseline_events,
    count(prev.events)                                  as baseline_weeks,
    cur.events / nullif(avg(prev.events), 0) - 1        as change_vs_baseline
from grid cur
left join grid prev
    on prev.event_key = cur.event_key
   and prev.event_date in (cur.event_date - 7, cur.event_date - 14, cur.event_date - 21, cur.event_date - 28)
group by 1, 2, 3
