-- A workspace counted as paid must have done the key action first, and both must fall inside their windows.
select * from {{ ref('fct_signup_funnel') }}
where (did_pay and not did_key_action)
   or (did_pay and first_paid_at < first_key_action_at)
   or (did_key_action and first_key_action_at not between signup_at and signup_at + interval {{ var('key_action_window_days') }} day)
   or (did_pay and first_paid_at > signup_at + interval {{ var('paid_window_days') }} day)
