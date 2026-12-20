{{ config(severity='warn', meta={'owner': 'analytics_engineering',
   'runbook': 'Check the loader for this source. Metrics that do not read it are unaffected; agents already quote the older data_as_of.'}) }}
-- A source is older than its own threshold in sources.yml. Each row carries the owner of the source.
select source_name, owner, status, hours_stale, warn_after_hours, data_as_of
from {{ ref('mon_source_freshness') }}
where status <> 'ok'
