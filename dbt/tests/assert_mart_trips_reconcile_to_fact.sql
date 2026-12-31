-- The mart must hold every fact trip and fare dollar: catches trips lost or
-- double-counted by its joins.
with f as (
    select count(*) as trips, sum(fare_amount) filter (where not is_reversed) as fare
    from {{ ref('fct_yellow_trips') }}
),
m as (
    select sum(trip_count) as trips, sum(fare_amount_sum) as fare
    from {{ ref('mart_borough_hourly_demand') }}
)
select f.*, m.trips as mart_trips, m.fare as mart_fare
from f cross join m
where f.trips <> m.trips or f.fare <> m.fare
