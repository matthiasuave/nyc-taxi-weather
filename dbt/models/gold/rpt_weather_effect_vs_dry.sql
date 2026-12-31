-- Gold report: each cell of rpt_weather_effect compared with dry weather.
-- Same grain. Dry rows stay in as the baseline (index 1, differences 0).
--
-- Rules:
--   1. Weekday/Weekend cells are compared with the Dry cell of the same borough,
--      hour of day and day type. No dry cell, no row.
--   2. 'All days' cells are built from rule 1, not from an all-days dry cell.
--      Weekend nights are much busier, and wet hours can fall mostly on weekdays,
--      so the dry baseline is each day type's dry demand weighted by its wet hours.
--   3. *_x_* columns are the differences times their weights (trips, tip-eligible
--      trips). They add up, so any selection rolls up as sum / sum.
with cells as (
    select * from {{ ref('rpt_weather_effect') }}
    where day_type <> 'All days'  -- rebuilt by rule 2
),

by_day_type as (
    select
        c.pickup_borough,
        c.hour_of_day,
        c.day_type,
        c.weather_condition,
        c.hours_observed,
        d.hours_observed                        as dry_hours_observed,
        c.trip_count,
        c.tip_eligible_trip_count,
        c.avg_trips_per_hour,
        d.avg_trips_per_hour                    as avg_trips_per_hour_dry,
        c.avg_fare - d.avg_fare                 as avg_fare_diff_vs_dry,
        c.tip_pct_of_fare - d.tip_pct_of_fare   as tip_pct_diff_vs_dry
    from cells as c
    inner join cells as d
        on  d.pickup_borough = c.pickup_borough
        and d.hour_of_day = c.hour_of_day
        and d.day_type = c.day_type
        and d.weather_condition = 'Dry'
),

with_weighted as (
    select
        *,
        avg_fare_diff_vs_dry * trip_count               as fare_diff_x_trips,
        tip_pct_diff_vs_dry * tip_eligible_trip_count   as tip_diff_x_tip_trips
    from by_day_type
),

all_days as (
    select
        pickup_borough,
        hour_of_day,
        'All days'                                      as day_type,
        weather_condition,
        sum(hours_observed)                             as hours_observed,
        min(dry_hours_observed)                         as dry_hours_observed,  -- the thinner baseline
        sum(trip_count)                                 as trip_count,
        sum(tip_eligible_trip_count)                    as tip_eligible_trip_count,
        sum(hours_observed * avg_trips_per_hour) / sum(hours_observed)     as avg_trips_per_hour,
        sum(hours_observed * avg_trips_per_hour_dry) / sum(hours_observed) as avg_trips_per_hour_dry,
        sum(fare_diff_x_trips)
            / nullif(sum(trip_count) filter (where fare_diff_x_trips is not null), 0)                 as avg_fare_diff_vs_dry,
        sum(tip_diff_x_tip_trips)
            / nullif(sum(tip_eligible_trip_count) filter (where tip_diff_x_tip_trips is not null), 0) as tip_pct_diff_vs_dry,
        sum(fare_diff_x_trips)                          as fare_diff_x_trips,
        sum(tip_diff_x_tip_trips)                       as tip_diff_x_tip_trips
    from with_weighted
    group by pickup_borough, hour_of_day, weather_condition
),

unioned as (
    select * from with_weighted
    union all by name
    select * from all_days
)

select
    pickup_borough,
    hour_of_day,
    day_type,
    weather_condition,
    hours_observed,
    dry_hours_observed,
    trip_count,
    tip_eligible_trip_count,
    avg_trips_per_hour,
    avg_trips_per_hour_dry,
    avg_trips_per_hour / nullif(avg_trips_per_hour_dry, 0) as demand_index_vs_dry,
    avg_fare_diff_vs_dry,
    tip_pct_diff_vs_dry,
    fare_diff_x_trips,
    tip_diff_x_tip_trips,
    -- MetricFlow requires a time column; each cell covers the whole window.
    (select min(weather_hour) from {{ ref('dim_weather_hour') }}) as period_start_at
from unioned
