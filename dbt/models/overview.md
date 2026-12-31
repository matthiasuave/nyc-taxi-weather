{% docs __overview__ %}
# NYC yellow taxi × weather

Medallion pipeline on DuckDB:

* **bronze**: files from `data/landing/` as loaded (original names/types) + lineage columns.
* **silver**: typed, renamed, deduplicated. Every trip row gets at most one `reject_reason`;
  clean rows go to `silver_yellow_trips`, the rest to `silver_yellow_trip_rejects` (quarantine).
  A singular test proves bronze = clean + rejected.
* **gold**: `fct_yellow_trips` (one row per trip), `dim_zone`, `dim_borough`, `dim_weather_hour`,
  `mart_borough_hourly_demand` (borough × hour, hours with no trips included),
  `rpt_weather_effect` (borough × hour of day × day type × weather) and
  `rpt_weather_effect_vs_dry` (each of those cells compared with dry weather).
* **semantic**: MetricFlow definitions over gold in `semantic/semantic_models.yml`. Entities join
  the fact and the mart to `dim_borough` and `dim_weather_hour`; metrics such as
  `avg_trips_per_hour`, `avg_fare` and `tip_pct` are sum ÷ sum at any grouping.
  `time_spine_hourly` is the hourly calendar MetricFlow requires. The dashboard queries these metrics.

Business rules (trip rejects, tip eligibility, weather buckets, day type) are named macros in
`macros/`, unit-tested in the model YAML. Their thresholds are dbt `vars` in `dbt_project.yml`.
{% enddocs %}
