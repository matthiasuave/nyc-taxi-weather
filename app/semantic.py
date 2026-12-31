"""Query the dbt semantic layer (MetricFlow) for the dashboard.

Metrics are asked for by name. MetricFlow writes the SQL from
dbt/models/semantic/semantic_models.yml and runs it on DuckDB.

The connection is read-only (dbt target `app`) and closed after each load,
because DuckDB blocks `make build` while any other process has the file open.

    python app/semantic.py --snapshot   # check the numbers, then write app/snapshot/weather_effect.parquet
"""

import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DBT_DIR = ROOT / "dbt"
SNAPSHOT = Path(__file__).parent / "snapshot" / "weather_effect.parquet"
DEFAULT_DB_PATH = Path(os.environ.get("DUCKDB_PATH", ROOT / "data" / "warehouse.duckdb"))

DAY_TYPES = ["All days", "Weekday", "Weekend"]
CELL_KEYS = ["pickup_borough", "hour_of_day", "day_type", "weather_condition"]

# Metrics per cell, and the MetricFlow dimensions to group by -> our column names.
METRICS = ["avg_trips_per_hour", "avg_fare", "tip_pct", "trips", "fare_trips", "tip_eligible_trips", "borough_hours_observed"]
GROUP_BY = {
    "pickup_borough__borough": "pickup_borough",
    "weather_hour__hour_of_day": "hour_of_day",
    "weather_hour__weather_condition": "weather_condition",
}
# Each cell's comparison with dry weather (computed in gold.rpt_weather_effect_vs_dry).
COMPARISON_METRICS = {
    "vs_dry_demand_dry": "avg_trips_per_hour_dry",
    "demand_index_vs_dry": "demand_index_vs_dry",
    "vs_dry_fare_diff_x_trips": "fare_diff_x_trips",
    "vs_dry_tip_diff_x_tip_trips": "tip_diff_x_tip_trips",
}
COMPARISON_GROUP_BY = {
    "pickup_borough__borough": "pickup_borough",
    "weather_cell__hour_of_day": "hour_of_day",
    "weather_cell__day_type": "day_type",
    "weather_cell__weather_condition": "weather_condition",
    "weather_cell__dry_hours_observed": "dry_hours_observed",
}


@contextmanager
def metricflow(db_path: Path):
    """A MetricFlow engine on the read-only `app` target. Releases the DuckDB file on exit."""
    os.environ["DUCKDB_PATH"] = str(db_path)  # dbt/profiles.yml reads these
    os.environ["DBT_TARGET"] = "app"
    from dbt.adapters.duckdb.connections import DuckDBConnectionManager
    from dbt_metricflow.cli.cli_configuration import CLIConfiguration

    cfg = CLIConfiguration()
    cfg.setup(dbt_profiles_path=DBT_DIR, dbt_project_path=DBT_DIR, configure_file_logging=False)
    try:
        if cfg.dbt_artifacts.adapter.config.target_name != "app":  # never take the write lock
            raise RuntimeError("expected dbt target 'app'")
        yield cfg.mf
    finally:
        # close_all_connections() alone leaves the DuckDB connection (and file lock)
        # open, so close the shared connection directly. _ENV is private: pinned version.
        cfg.dbt_artifacts.adapter.cleanup_connections()
        if DuckDBConnectionManager._ENV is not None:
            DuckDBConnectionManager._ENV.close()
        DuckDBConnectionManager.close_all_connections()


def dim(name: str) -> str:
    """A dimension reference for a MetricFlow `where` filter."""
    return "{{ Dimension('" + name + "') }}"


def query(mf, metrics: list[str], group_by: dict[str, str], where: list[str] | None = None) -> tuple[pd.DataFrame, str]:
    """Run one MetricFlow query. Returns the rows (group-by columns renamed) and the SQL it ran."""
    from metricflow.engine.metricflow_engine import MetricFlowQueryRequest

    request = MetricFlowQueryRequest.create(metric_names=metrics, group_by_names=list(group_by), where_constraints=where)
    result = mf.query(request)
    table = result.result_df
    df = pd.DataFrame({c: list(table.column_values_iterator(i)) for i, c in enumerate(table.column_names)})
    return df.rename(columns=group_by), result.sql


def query_weather_effect(db_path: Path = DEFAULT_DB_PATH) -> tuple[pd.DataFrame, dict[str, str], str, str]:
    """One row per cell (borough, hour of day, day type, weather) with its metrics and dry comparison.

    Returns the cells, the SQL per day type, the comparison SQL and the period covered.
    Each day type is its own query, because ratios cannot be added across day types.
    """
    frames, sql = [], {}
    with metricflow(db_path) as mf:
        for day_type in DAY_TYPES:
            where = None if day_type == "All days" else [f"{dim('weather_hour__day_type')} = '{day_type}'"]
            df, sql[day_type] = query(mf, METRICS, GROUP_BY, where)
            frames.append(df.assign(day_type=day_type))
        vs_dry, comparison_sql = query(mf, list(COMPARISON_METRICS), COMPARISON_GROUP_BY)
        months, _ = query(mf, ["trips"], {"metric_time__month": "month"})

    cells = pd.concat(frames, ignore_index=True)
    cells["hour_of_day"] = cells.hour_of_day.astype(int)
    for c in ["trips", "fare_trips", "tip_eligible_trips", "borough_hours_observed"]:
        cells[c] = cells[c].fillna(0).astype(int)
    vs_dry = vs_dry.rename(columns=COMPARISON_METRICS).astype({"hour_of_day": int})
    cells = cells.merge(vs_dry, on=CELL_KEYS, how="left", validate="one_to_one")  # no dry baseline -> nulls
    period = f"{months.month.min():%Y-%m} to {months.month.max():%Y-%m}"
    return cells, sql, comparison_sql, period


def query_vs_dry_by_borough(min_hours: int, db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    """The *_vs_dry metrics per borough, weather and day type, over cells where both
    sides have at least `min_hours` hours. Used to check the dashboard's roll-ups."""
    where = [
        f"{dim('weather_cell__weather_condition')} <> 'Dry'",
        f"{dim('weather_cell__hours_observed')} >= {int(min_hours)}",
        f"{dim('weather_cell__dry_hours_observed')} >= {int(min_hours)}",
    ]
    group_by = {
        "pickup_borough__borough": "pickup_borough",
        "weather_cell__weather_condition": "weather_condition",
        "weather_cell__day_type": "day_type",
    }
    with metricflow(db_path) as mf:
        df, _ = query(mf, ["demand_change_vs_dry", "fare_change_vs_dry", "tip_change_vs_dry"], group_by, where)
    return df


def same(a: pd.Series, b: pd.Series) -> pd.Series:
    """Equal to within 1e-9, or both null."""
    a, b = a.astype(float), b.astype(float)
    return ((a - b).abs() < 1e-9) | (a.isna() & b.isna())


def reconcile(cells: pd.DataFrame, db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    """Cells where the semantic layer and gold.rpt_weather_effect (separate SQL) disagree."""
    import duckdb

    with duckdb.connect(str(db_path), read_only=True) as con:
        rpt = con.sql(
            "select pickup_borough, hour_of_day, day_type, weather_condition, hours_observed, trip_count, "
            "avg_trips_per_hour as rpt_avg_trips_per_hour, avg_fare as rpt_avg_fare, tip_pct_of_fare "
            "from gold.rpt_weather_effect"
        ).df()
    m = cells.merge(rpt, on=CELL_KEYS, how="outer", indicator=True)
    ok = (
        (m._merge == "both")
        & (m.borough_hours_observed == m.hours_observed)
        & (m.trips == m.trip_count)
        & same(m.avg_trips_per_hour, m.rpt_avg_trips_per_hour)
        & same(m.avg_fare, m.rpt_avg_fare)
        & same(m.tip_pct, m.tip_pct_of_fare)
    )
    return m[~ok]


def reconcile_rollups(cells: pd.DataFrame, min_hours: int, db_path: Path = DEFAULT_DB_PATH) -> pd.DataFrame:
    """Rows where the dashboard's per-borough roll-up (analysis.py) and the *_vs_dry metrics disagree."""
    import analysis

    boroughs = list(cells.pickup_borough.unique())
    app = pd.concat(
        analysis.effect_vs_dry_by_borough(
            analysis.filter_cells(cells, boroughs=boroughs, day_type=d, min_hours=min_hours), min_hours=min_hours
        ).assign(day_type=d)
        for d in DAY_TYPES
    )
    m = app.merge(query_vs_dry_by_borough(min_hours, db_path), on=["pickup_borough", "weather_condition", "day_type"],
                  how="outer", indicator=True)
    ok = (
        (m._merge == "both")
        & same(m.demand_change, m.demand_change_vs_dry)
        & same(m.fare_change, m.fare_change_vs_dry)
        & same(m.tip_change_pp / 100, m.tip_change_vs_dry)
    )
    return m[~ok]


def main() -> int:
    if "--snapshot" not in sys.argv:
        print(__doc__)
        return 2
    cells, _, _, _ = query_weather_effect()
    bad = reconcile(cells)
    if not bad.empty:
        print(f"semantic layer disagrees with gold.rpt_weather_effect on {len(bad)} cells:\n{bad.head(20)}")
        return 1
    for min_hours in (1, 3):
        bad = reconcile_rollups(cells, min_hours)
        if not bad.empty:
            print(f"dashboard roll-up disagrees with the *_vs_dry metrics (min_hours={min_hours}):\n{bad.head(20)}")
            return 1
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    cells.to_parquet(SNAPSHOT, index=False)
    print(f"checked {len(cells)} cells and the dashboard roll-ups; wrote {SNAPSHOT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
