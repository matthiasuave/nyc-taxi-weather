-- Gold dimension: one row per borough. The shared borough key for the fact,
-- the mart and the semantic layer.
select
    borough,
    bool_and(is_nyc_borough) as is_nyc_borough
from {{ ref('silver_taxi_zones') }}
group by borough
