-- anonymous_id -> user_id from identify calls (DESIGN §5.1, step 2).
-- Each anonymous_id maps to the FIRST user it was identified as; a device later identified as
-- another user is flagged (shared device). Two known users are never merged.
with pairs as (
    select anonymous_id, user_id, min(identified_at) as first_identified_at
    from {{ ref('stg_rs_identifies') }}
    where anonymous_id is not null and user_id is not null
    group by 1, 2
)
select
    anonymous_id,
    user_id,
    first_identified_at,
    lead(first_identified_at) over (partition by anonymous_id order by first_identified_at) as valid_to,
    count(*) over (partition by anonymous_id) > 1 as is_shared_device
from pairs
qualify row_number() over (partition by anonymous_id order by first_identified_at) = 1
