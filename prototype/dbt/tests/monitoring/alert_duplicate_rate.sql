{{ config(severity='warn', meta={'owner': 'analytics_engineering',
   'runbook': 'Silver already removes duplicates, so numbers are right. Find out why the loader is replaying.'}) }}
-- Redelivered copies in Raw over the last 7 load days. Normal is about 1%; above 3% the loader is replaying.
with recent as (
    select message_id from {{ ref('stg_rs_tracks') }}
    where loaded_at > (select max(loaded_at) from {{ ref('stg_rs_tracks') }}) - interval 7 day
)
select count(*) as deliveries, count(distinct message_id) as messages,
       round(count(*) * 1.0 / count(distinct message_id) - 1, 3) as duplicate_rate
from recent
having count(*) * 1.0 / count(distinct message_id) - 1 > 0.03
