-- Gold dimension: one row per local hour of weather, with buckets (macros/weather_rules.sql).
-- fct_yellow_trips.pickup_hour joins to weather_hour.
select
    weather_hour,
    hour(weather_hour)                          as hour_of_day,
    {{ day_type('weather_hour') }}             as day_type,
    temperature_c,
    precipitation_mm,
    rain_mm,
    snowfall_cm,
    wind_speed_kmh,
    cloud_cover_pct,
    wmo_weather_code,
    {{ weather_condition('snowfall_cm', 'precipitation_mm') }} as weather_condition,
    {{ temperature_band('temperature_c') }}    as temperature_band
from {{ ref('silver_weather_hourly') }}
