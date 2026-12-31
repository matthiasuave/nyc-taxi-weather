-- Silver: typed zone lookup with clean borough labels.
-- Zones 264 (Unknown) and 265 (Outside NYC) are real TLC codes, so they are kept.
select
    cast("LocationID" as integer)                    as location_id,
    case
        when "LocationID" = '265' then 'Outside NYC'
        when "Borough" in ('Unknown', 'N/A') or "Borough" is null then 'Unknown'
        else "Borough"
    end                                              as borough,
    nullif("Zone", 'N/A')                            as zone_name,
    nullif("service_zone", 'N/A')                    as service_zone,
    "Borough" in ('Manhattan', 'Brooklyn', 'Queens', 'Bronx', 'Staten Island')
                                                     as is_nyc_borough
from {{ ref('bronze_taxi_zones') }}
