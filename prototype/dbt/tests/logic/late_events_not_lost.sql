-- Every message delivered to Raw reaches product_events, however late it was loaded. Fails if an event first arrives
-- later than event_lookback_days; the fix is a backfill of that day.
select count(*) as missing
from {{ ref('stg_rs_tracks') }} t
left join {{ ref('product_events') }} e using (message_id)
where e.message_id is null
having count(*) > 0
