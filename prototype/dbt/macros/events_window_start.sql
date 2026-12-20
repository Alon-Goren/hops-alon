{#
  First event_date an incremental run rebuilds: the last load already processed, minus the lookback.
  Anchored on what the table has seen, not on today, so a run after an outage catches up by itself.
  None on a full refresh.
#}
{% macro events_window_start() %}
    {% if execute and is_incremental() %}
        {% set last_load = run_query('select cast(max(loaded_at) as date) from ' ~ this).columns[0].values()[0] %}
        {% if last_load %}
            {{ return((last_load - modules.datetime.timedelta(days=var('event_lookback_days'))).isoformat()[:10]) }}
        {% endif %}
    {% endif %}
    {{ return(none) }}
{% endmacro %}
