# NYC taxi demand × weather: an end-to-end dbt pipeline

Three months (Jan–Mar 2026) of NYC yellow taxi trips (11.1M rows), the TLC zone lookup and hourly
Open-Meteo weather, modelled in dbt (bronze → silver → gold) on DuckDB. A Streamlit page answers:
*How does weather affect taxi demand, average fare and tip percentage, by pickup borough and hour of day?*

**Live dashboard:** https://nyc-taxi-weather-lv57mdcgse5vgegora47gj.streamlit.app/ (reads the checked snapshot;
`make all` runs the same page locally on the live semantic layer).

Sources: [TLC trip record data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) (yellow trips and
the zone lookup; codes and columns from the [yellow trip data dictionary](https://www.nyc.gov/assets/tlc/downloads/pdf/data_dictionary_trip_records_yellow.pdf))
and the [Open-Meteo historical weather API](https://open-meteo.com/en/docs/historical-weather-api).

## Architecture

```mermaid
flowchart LR
  subgraph SRC["Public sources (HTTPS)"]
    T["TLC yellow trips<br/>parquet, one file per month"]
    Z["TLC zone lookup<br/>CSV"]
    W["Open-Meteo archive API<br/>JSON, hourly"]
  end

  EL["el/extract_load.py<br/>run per source: --source trips|zones|weather<br/>idempotent · atomic · retried<br/>a failed source doesn't block the others<br/>+ manifest with checksums"]

  subgraph LZ["Landing zone: data/landing/ (stand-in for S3)"]
    LT["trips/*.parquet"]
    LZC["zones/*.csv"]
    LW["weather/*.json"]
  end

  subgraph WH["dbt on DuckDB: data/warehouse.duckdb"]
    B["<b>Bronze</b><br/>files as loaded<br/>+ lineage columns"]
    V["silver_trips_validated<br/>at most one reject_reason per row"]
    S["<b>Silver</b><br/>clean trips · zones · weather"]
    Q["<b>Quarantine</b><br/>silver_yellow_trip_rejects"]
    G["<b>Gold: star schema</b><br/>fct_yellow_trips<br/>dim_zone · dim_borough · dim_weather_hour"]
    MART["<b>Gold: mart</b><br/>mart_borough_hourly_demand<br/>borough × hour, complete spine"]
    RPT["<b>Gold: reports</b><br/>rpt_weather_effect<br/>rpt_weather_effect_vs_dry"]
  end

  SL["<b>Semantic layer</b><br/>MetricFlow metrics<br/>+ saved queries"]
  SNAP["app/snapshot/*.parquet"]
  APP["<b>Streamlit dashboard</b>"]

  T & Z & W --> EL
  EL --> LT & LZC & LW
  LT & LZC & LW --> B
  B --> V
  V -->|clean| S
  V -->|rejected| Q
  S --> G --> MART --> RPT
  G & MART & RPT --> SL
  SL -->|metrics by name| APP
  SL -->|make snapshot| SNAP
  RPT -.->|"must match on all 1,800 cells"| SNAP
  SNAP -.->|"fallback when no warehouse"| APP
```

- **Orchestration:** a `Makefile`. `make pipeline` = extract → `dbt build` → snapshot.
- **Tests:** `dbt build` tests each model right after building it; a failure stops everything downstream.
- **Dashboard:** reads the semantic layer through a read-only connection, closed after each load.

## Run it

Needs `python3.12` and about 5 GB of disk (the warehouse is about 4 GB). The first run downloads about 190 MB and takes about 2 minutes.

```bash
git clone <this repo> && cd <repo>
make all          # all in one: setup + pipeline, then the dashboard on http://localhost:8501

# or step by step:
make setup        # venv + pinned Python and dbt packages
make pipeline     # download -> dbt build (70 tests) -> checked snapshot for the dashboard
make test         # 38 Python unit tests, about 1 s, no network needed
make app          # dashboard on http://localhost:8501
make docs         # optional: dbt docs and lineage on http://localhost:8080
make metrics      # optional: query the semantic layer
```

Other months: `make pipeline START_MONTH=2025-06 N_MONTHS=3`.

## Layout

```
el/extract_load.py   download sources into data/landing/, unchanged; skip existing, validate, retry, manifest;
                     `--source trips|zones|weather` runs one source, and one failing source doesn't block the others
dbt/models/bronze    landing files as loaded + _source_file / _source_period / _loaded_at
dbt/models/silver    typed and deduplicated; silver_trips_validated gives each row a reject_reason ->
                     silver_yellow_trips (clean) + silver_yellow_trip_rejects (quarantine)
dbt/models/gold      fct_yellow_trips, dim_zone, dim_borough, dim_weather_hour, mart_borough_hourly_demand,
                     rpt_weather_effect, rpt_weather_effect_vs_dry
dbt/macros           business rules, one macro each (trip_reject_reason, is_tip_eligible, weather_condition, ...)
dbt/packages.yml     dbt_utils (surrogate key, expression and uniqueness tests), pinned; installed by make setup
dbt/tests            row reconciliation, reject-rate alert, mart = fact totals
dbt/models/semantic  MetricFlow semantic models, metrics, saved queries, hourly time spine
app/semantic.py      queries the semantic layer; `--snapshot` checks it, then writes the snapshot
app/sources.py       data source: the semantic layer, or the snapshot if there is no warehouse
app/analysis.py      filters and sums the selected cells (unit-tested)
app/app.py           Streamlit layout and charts
app/requirements.txt the 4 packages the hosted dashboard needs (snapshot only, no dbt)
tests/               pytest: extract/load, analysis, source selection
```

## Semantic layer

`dbt/models/semantic/` defines each metric once: `trips`, `avg_trips_per_hour`, `avg_fare`, `tip_pct`, and the
`*_vs_dry` comparisons. Borough and weather hour are shared keys, so any metric can be split by any borough or
weather column. The saved query `weather_effect_by_borough_hour` answers the exercise question;
`weather_effect_vs_dry_by_borough` gives the headline per borough.

**The comparison with dry weather is a business rule, so it is in gold.** `rpt_weather_effect_vs_dry` compares each
weekday and weekend cell with the dry cell of the same borough, hour of day and day type. "All days" combines the two,
weighted by when the weather fell, so the weekday/weekend mix is not mistaken for weather. Differences are stored
multiplied by their weights (e.g. fare difference × trips), so any selection rolls up as sum / sum.

**The dashboard holds no rules.** It asks MetricFlow for metrics by name, then for the boroughs you select it sums
and divides, the same formula as the `*_vs_dry` metrics. It does that itself so the hosted snapshot needs no
warehouse. `make snapshot` fails unless the semantic layer matches the separate SQL in `rpt_weather_effect` on all
1,800 cells, and the dashboard's roll-ups match the metrics.

```bash
make metrics METRICS="--metrics trips,avg_fare,tip_pct --group-by weather_hour__temperature_band,trip__payment_type_name"
make metrics METRICS="--saved-query weather_effect_vs_dry_by_borough"
```

Open-source MetricFlow only compiles metrics to SQL; serving them to BI tools needs dbt Cloud or another engine.
`app/semantic.py` therefore uses `dbt_metricflow`'s CLI setup and one private dbt-duckdb attribute (to release the
file). Both are pinned, but could break on upgrade.

### Why MetricFlow, not Cube OSS

MetricFlow defines metrics and compiles them to SQL. Cube OSS also serves them (SQL, REST and GraphQL APIs), caches
pre-aggregations and adds row-level security.

| | MetricFlow (OSS) | Cube OSS |
|---|---|---|
| Definitions live | in the dbt project, with the models' CI, docs and lineage | a separate project, defined again |
| BI tool access | none (CLI, internal Python API) | SQL, REST, GraphQL |
| Performance at scale | every query hits the warehouse | pre-aggregations and caching |
| To run | nothing | API service, cache, refresh worker |

Here MetricFlow fits: dbt is required, there is one consumer, and nothing extra to run. Cube would win with several
BI tools, customer-facing analytics or 10–100× the volume. With dbt Cloud, MetricFlow's hosted APIs would.

## Bad data found, and how it is handled

| Issue (Jan–Mar 2026) | Rows | Handling |
|---|---|---|
| Pickup equals dropoff (zero duration) | 134,792 | rejected |
| Negative amounts: refund, void or dispute rows. About 90% mirror an original trip with the same vendor, timestamps and zones and a negated total | 88,623 | negative row rejected; the original is kept for demand and flagged `is_reversed` so it is excluded from fare and tip metrics |
| Zero fare | 5,656 | rejected |
| Trip longer than 12 h, or longer than 250 miles, or fare above $1,000 | 2,674 | rejected (thresholds are dbt `vars`) |
| Pickup outside the month the file covers; dropoff before pickup | 45 | rejected |
| Exact duplicate rows | 0 here | deduplicated on a hash of all columns (the feed has no trip ID) |
| Missing `passenger_count` and rate code, `payment_type` 0 (flex fare) | about 3M | **kept** (real trips) and flagged `has_missing_trip_metadata` |
| Rate code 99 card trips never record a tip (0.0% of 350k) | 350k | excluded from tip %. Including them showed Brooklyn tips at 2% instead of 18% |
| "Tip" larger than the fare and over $20, e.g. $453 on a $3 fare with 0 miles | 3,351 | kept, flagged `is_tip_outlier`, excluded from tip % |
| Zones 264 (Unknown) and 265 (Outside NYC) | | kept; these are valid codes |

Rejected rows are **quarantined, not deleted**. A test checks bronze rows = clean + rejected. A warning fires if a
month's reject rate exceeds 5%.

## Findings (dashboard defaults: five boroughs, all days)

Each weather type vs dry hours at the same borough, hour of day and day type:
- **Snow:** demand −26% in Manhattan, −31% in Queens, −13 to −16% in Brooklyn and the Bronx. Average fares rise
  $0.65–1.91 in Manhattan, Brooklyn and the Bronx, driven by trips off the standard meter, mostly app-booked Flex
  Fare (standard-meter fares in Manhattan and Brooklyn move < $0.50). Queens falls $2.85 because airport pickups
  nearly halve (67% → 55% of Queens trips); airport and local fares barely move. Tip % moves < 1.5 pp.
- **Light rain:** demand +10% in Manhattan, +2–3% in Brooklyn, Queens and the Bronx. Fares move < $0.30; tip % < 0.3 pp except the Bronx (+2.3 pp).
- **By hour of day:** snow cuts demand from morning to late evening (Manhattan −29% to −35%) but raises it
  overnight in Manhattan, Brooklyn and the Bronx (+24% to +36%), on very few storm nights. Light rain adds most at
  night and in the evening rush (Manhattan +18%, +15%), little at midday.
- **Weekday/weekend mix:** 23 of 24 light-rain night hours (midnight–4 a.m.) were weekdays, but 30% of dry night hours
  were the far busier weekend nights. Against an all-days dry average, light rain seemed to cut night demand by ~45%;
  like for like, Manhattan night demand is +18%. That is why "All days" is built from the day-type comparisons.
- **Moderate rain (≥ 2.5 mm/h):** only 11 hours, too few to conclude anything. Its city-wide figure went from −29%
  to +26% when the baseline was corrected.
- **Staten Island** has very few pickups, so its numbers swing widely.

All descriptive: one winter, a few snowstorms, and confounded with holidays and season.

## Testing strategy

| What | Checks | How |
|---|---|---|
| Extract/load: 24 pytest | month arithmetic, validators rejecting error pages sent with HTTP 200, atomic writes, which errors are retried, skipping existing files, one failing source not blocking the others, rerunning only what failed | fake HTTP client and a temp folder, no network |
| Business rules: 4 dbt unit tests | each reject rule and their order, duplicates, refunds, tip eligibility and outliers, weather buckets, the dry baseline incl. "All days" | hand-made rows, so every case is tested even if the data lacks it |
| Data: 66 dbt data tests | keys, relationships, accepted values, source precision, bronze = clean + rejected, no missing weather hours, mart = fact totals, reject-rate warning | run on the real data inside `dbt build` |
| Metrics | semantic layer = `rpt_weather_effect` on 1,800 cells; dashboard roll-ups = `*_vs_dry` metrics | `make snapshot` fails on any difference |
| Dashboard: 14 pytest | filters, cells without a dry baseline, sum / sum roll-ups (all-null stays null, as in SQL), weighting, snapshot fallback | small tables with hand-worked answers |

## Decisions and known gaps

**Choices.** *EL:* a plain Python script lands files unchanged; bronze reads them, so any month can be replayed.
dlt or Airbyte would be too heavy for three sources. *Engine:* DuckDB, in-process with nothing to run; the full build
takes about 18 s. *Viz:* Streamlit on the semantic layer, so metrics are defined only in dbt. *At 10–100×:* land in
S3/GCS, move to MotherDuck, Snowflake or BigQuery (small dialect fixes), make the trip models incremental by
`_source_period`, and orchestrate monthly loads and backfills with Airflow or Dagster.

**Modelling.** One row per trip, keyed by an md5 of all columns (the feed has no ID). Bad rows are quarantined with
a reason; odd but real rows are kept and flagged. Demand uses a complete borough × hour spine, and ratios are
recomputed from sums. Tests catch lost or duplicated rows, broken keys and reject-rate drift; they cannot catch
values that look plausible (one vendor's rate-code-99 card trips never record a tip; found by profiling).

**Gaps, in the order I would fix them:**
1. **Incremental loads and orchestration**: everything is rebuilt each run, with no scheduler or backfills. First,
   because cost grows with every month and CI and alerting build on it.
2. **CI/CD and environments**: the CI workflow has never run; no dev/prod split (`generate_schema_name` is the hook).
3. **Observability**: results only go to stdout; no freshness, volume or reject-rate alerts.
4. **Data quality**: one weather point for five boroughs, approximate DST hours, rules from three months of data, no contracts.
5. **Security, access, cost, ownership**: public data so no secrets, but a DuckDB file has no access control and models have no owners.

## Agent use

I set the architecture, the medallion boundaries, the data-quality policy (quarantine versus flag versus keep) and
the metric definitions, and checked every number the agent reported. The agent (Claude Code) profiled the data,
scaffolded code and YAML, and investigated anomalies under my direction: matching refunds to originals, rate code 99
tips, and a redundant join condition that slowed a model from 8 s to 217 s (removed; EXPLAIN showed it forced
a nested-loop join).
