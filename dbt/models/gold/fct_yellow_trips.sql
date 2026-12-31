-- Gold fact: one row per clean trip.
-- Keys: pickup/dropoff_location_id -> dim_zone, pickup_hour -> dim_weather_hour,
-- pickup_borough -> dim_borough. Vendor, payment type and rate code names are
-- copied in from the seeds rather than kept as separate dimensions.
select
    t.trip_id,
    t.pickup_at,
    t.dropoff_at,
    t.pickup_hour,
    {{ is_weekend('t.pickup_at') }}                  as is_weekend,
    t.pickup_location_id,
    pz.borough                                      as pickup_borough,
    t.dropoff_location_id,
    t.vendor_id,
    v.vendor_name,
    t.payment_type_id,
    p.payment_type_name,
    t.rate_code_id,
    r.rate_code_name,
    t.passenger_count,
    t.trip_distance_miles,
    t.trip_duration_minutes,
    t.fare_amount,
    t.tip_amount,
    t.tolls_amount,
    t.total_amount,
    case when t.is_tip_eligible then t.tip_amount / t.fare_amount end as tip_pct_of_fare,
    t.is_reversed,
    t.is_tip_outlier,
    t.is_tip_eligible,
    t.has_missing_trip_metadata
from {{ ref('silver_yellow_trips') }} as t
left join {{ ref('vendors') }}        as v on v.vendor_id = t.vendor_id
left join {{ ref('payment_types') }}  as p on p.payment_type_id = t.payment_type_id
left join {{ ref('rate_codes') }}     as r on r.rate_code_id = t.rate_code_id
left join {{ ref('dim_zone') }}       as pz on pz.location_id = t.pickup_location_id
