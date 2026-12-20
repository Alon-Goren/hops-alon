-- Columns tagged `contains_pii` in Bronze must not exist in Gold under the same name. Agents read only Gold.
-- A guard against accidents, not access control: that is enforced in BigQuery (DESIGN A6).
{% set pii = [] %}
{% if execute %}
  {% for n in graph.nodes.values() if n.resource_type == 'model' %}
    {% for c in n.columns.values() if c.meta.get('contains_pii') or c.config.meta.get('contains_pii') %}{% do pii.append(c.name) %}{% endfor %}
  {% endfor %}
{% endif %}
-- depends_on: {{ ref('dim_workspaces') }}, {{ ref('fct_user_activity_daily') }}, {{ ref('fct_signup_funnel') }}, {{ ref('fct_feature_adoption_weekly') }}
select table_name, column_name
from information_schema.columns
where table_schema = 'gold' and column_name in ('{{ pii | unique | join("', '") }}')
