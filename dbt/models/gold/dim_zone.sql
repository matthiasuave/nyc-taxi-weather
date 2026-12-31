-- Gold dimension: one row per TLC taxi zone.
select
    location_id,
    borough,
    zone_name,
    service_zone,
    is_nyc_borough
from {{ ref('silver_taxi_zones') }}
