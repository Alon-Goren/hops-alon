{{ config(materialized='table') }}
-- Daily time spine required by MetricFlow.
{{ dbt.date_spine('day', "cast('2026-01-01' as date)", "cast('2028-01-01' as date)") }}
