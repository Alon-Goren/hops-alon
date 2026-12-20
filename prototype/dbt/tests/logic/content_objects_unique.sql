-- Grain of stg_app_content_objects: object_type x object_id.
select object_type, object_id from {{ ref('stg_app_content_objects') }} group by 1, 2 having count(*) > 1
