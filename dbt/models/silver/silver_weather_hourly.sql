-- Silver: typed hourly weather, one row per local hour (the TLC also uses local time).
-- Deduplicated on the hour in case monthly files overlap.
with typed as (
    select
        cast(time as timestamp)            as weather_hour,
        cast(temperature_2m as double)     as temperature_c,
        cast(precipitation as double)      as precipitation_mm,
        cast(rain as double)               as rain_mm,
        cast(snowfall as double)           as snowfall_cm,
        cast(wind_speed_10m as double)     as wind_speed_kmh,
        cast(cloud_cover as integer)       as cloud_cover_pct,
        cast(weather_code as integer)      as wmo_weather_code,
        _source_file,
        _loaded_at
    from {{ ref('bronze_weather_hourly') }}
)

select *
from typed
where weather_hour is not null
qualify row_number() over (partition by weather_hour order by _loaded_at desc, _source_file desc) = 1
