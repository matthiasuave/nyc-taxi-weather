-- Gold report: demand, fare and tip % by borough, hour of day, day type and weather.
-- One row per (pickup_borough, hour_of_day, day_type, weather_condition); the second
-- grouping set adds day_type = 'All days'.
-- Demand = average trips per hour observed in that weather, because Dry has far
-- more hours than Snow.
select
    pickup_borough,
    hour_of_day,
    coalesce(day_type, 'All days')                           as day_type,
    weather_condition,
    count(*)                                                 as hours_observed,
    sum(trip_count)                                          as trip_count,
    sum(trip_count) / count(*)                               as avg_trips_per_hour,
    sum(fare_amount_sum) / nullif(sum(fare_trip_count), 0)   as avg_fare,
    sum(tip_amount_sum) / nullif(sum(tip_base_fare_sum), 0)  as tip_pct_of_fare,
    sum(tip_eligible_trip_count)                             as tip_eligible_trip_count
from {{ ref('mart_borough_hourly_demand') }}
group by grouping sets (
    (pickup_borough, hour_of_day, day_type, weather_condition),
    (pickup_borough, hour_of_day, weather_condition)
)
