-- Bronze: Open-Meteo JSON, one row per hour (the API returns parallel arrays).
-- No casting or cleaning; response metadata (coordinates, timezone, units) kept per row.
select
    unnest(hourly.time)            as time,
    unnest(hourly.temperature_2m)  as temperature_2m,
    unnest(hourly.precipitation)   as precipitation,
    unnest(hourly.rain)            as rain,
    unnest(hourly.snowfall)        as snowfall,
    unnest(hourly.wind_speed_10m)  as wind_speed_10m,
    unnest(hourly.cloud_cover)     as cloud_cover,
    unnest(hourly.weather_code)    as weather_code,
    latitude,
    longitude,
    timezone,
    to_json(hourly_units)          as hourly_units,
    filename                       as _source_file,
    current_timestamp              as _loaded_at
from {{ source('landing', 'weather_responses') }}
