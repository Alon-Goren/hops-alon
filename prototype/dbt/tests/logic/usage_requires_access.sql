-- A workspace used a gated feature in a week when its flag was off: a flag leak, or missing flag history.
select * from {{ ref('fct_feature_adoption_weekly') }}
where has_usage and not is_eligible
