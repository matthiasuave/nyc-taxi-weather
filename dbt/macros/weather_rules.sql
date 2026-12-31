{#- Dry / Light rain / Moderate rain / Heavy rain / Snow. Snow first, because
    precipitation includes melted snow. Thresholds: vars *_rain_mm_per_hour. -#}
{% macro weather_condition(snowfall_cm, precipitation_mm) -%}
case
    when {{ snowfall_cm }} > 0                                          then 'Snow'
    when {{ precipitation_mm }} > {{ var('heavy_rain_mm_per_hour') }}      then 'Heavy rain'
    when {{ precipitation_mm }} >= {{ var('moderate_rain_mm_per_hour') }}  then 'Moderate rain'
    when {{ precipitation_mm }} > 0                                     then 'Light rain'
    else 'Dry'
end
{%- endmacro %}


{#- 10°C bands, numbered so they sort in order. -#}
{% macro temperature_band(temperature_c) -%}
case
    when {{ temperature_c }} < 0  then '1. Below 0°C'
    when {{ temperature_c }} < 10 then '2. 0-10°C'
    when {{ temperature_c }} < 20 then '3. 10-20°C'
    else '4. 20°C+'
end
{%- endmacro %}
