-- Gold mart: one row per (pickup_borough, weather_hour), with that hour's weather.
-- The spine has every borough x every hour, so hours with no pickups count as 0
-- (otherwise quiet hours drop out and average demand looks too high).
-- Only sums and counts are stored, so ratios can be recomputed at any level.
with spine as (
    select w.weather_hour, b.borough
    from {{ ref('dim_weather_hour') }} as w
    cross join {{ ref('dim_borough') }} as b
),

trips as (
    select
        f.pickup_borough,
        f.pickup_hour,
        count(*)                                                    as trip_count,
        count(*) filter (where not f.is_reversed)                   as fare_trip_count,
        sum(f.fare_amount) filter (where not f.is_reversed)         as fare_amount_sum,
        count(*) filter (where f.is_tip_eligible)                   as tip_eligible_trip_count,
        sum(f.tip_amount) filter (where f.is_tip_eligible)          as tip_amount_sum,
        sum(f.fare_amount) filter (where f.is_tip_eligible)         as tip_base_fare_sum
    from {{ ref('fct_yellow_trips') }} as f
    group by all
)

select
    s.borough                                   as pickup_borough,
    s.weather_hour,
    w.hour_of_day,
    w.day_type,
    w.weather_condition,
    coalesce(t.trip_count, 0)                   as trip_count,
    coalesce(t.fare_trip_count, 0)              as fare_trip_count,
    coalesce(t.fare_amount_sum, 0)              as fare_amount_sum,
    coalesce(t.tip_eligible_trip_count, 0)      as tip_eligible_trip_count,
    coalesce(t.tip_amount_sum, 0)               as tip_amount_sum,
    coalesce(t.tip_base_fare_sum, 0)            as tip_base_fare_sum
from spine as s
join {{ ref('dim_weather_hour') }} as w on w.weather_hour = s.weather_hour
left join trips as t
    on  t.pickup_borough = s.borough
    and t.pickup_hour = s.weather_hour
