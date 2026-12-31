"""Dashboard roll-ups: filter the cells the user selected, sum them, divide.

Pure pandas (unit-tested in tests/test_analysis.py). The comparison rules live in
dbt (gold.rpt_weather_effect_vs_dry); this uses the same sum / sum formula as the
*_vs_dry metrics, and `make snapshot` checks that the two agree.
"""

import pandas as pd

DRY = "Dry"
CONDITIONS = [DRY, "Light rain", "Moderate rain", "Heavy rain", "Snow"]
WET_CONDITIONS = [c for c in CONDITIONS if c != DRY]
ADDITIVE = {  # output column -> cell column; all are summed
    "weather_hours": "borough_hours_observed",
    "demand": "avg_trips_per_hour",
    "demand_dry": "avg_trips_per_hour_dry",
    "fare_diff_x_trips": "fare_diff_x_trips",
    "trips": "trips",
    "tip_diff_x_tip_trips": "tip_diff_x_tip_trips",
    "tip_eligible_trips": "tip_eligible_trips",
}


def filter_cells(cells: pd.DataFrame, *, boroughs: list[str], day_type: str, min_hours: int) -> pd.DataFrame:
    """Cells for the chosen boroughs and day type, with at least `min_hours` weather-hours observed."""
    keep = (
        cells.pickup_borough.isin(boroughs)
        & (cells.day_type == day_type)
        & (cells.borough_hours_observed >= min_hours)
    )
    return cells[keep].copy()


def _changes(sums: pd.DataFrame) -> pd.DataFrame:
    """The three comparisons from summed components (same formulas as the *_vs_dry metrics)."""
    return sums.assign(
        demand_change=sums.demand / sums.demand_dry - 1,
        fare_change=sums.fare_diff_x_trips / sums.trips,
        tip_change_pp=100 * sums.tip_diff_x_tip_trips / sums.tip_eligible_trips,
    )


def effect_vs_dry_by_borough(cells: pd.DataFrame, *, min_hours: int) -> pd.DataFrame:
    """Each wet condition vs dry weather, per borough: sum the wet cells whose dry
    baseline also has `min_hours` hours, then divide. The sums are kept for `headline()`."""
    wet = cells[(cells.weather_condition != DRY) & (cells.dry_hours_observed >= min_hours)]
    # min_count=1: a sum of only nulls stays null, as in SQL (pandas would give 0).
    sums = (
        wet.groupby(["pickup_borough", "weather_condition"], as_index=False)[list(ADDITIVE.values())]
        .sum(min_count=1)
        .rename(columns={col: out for out, col in ADDITIVE.items()})
    )
    return _changes(sums)


def headline(by_borough: pd.DataFrame) -> dict[str, pd.Series | None]:
    """One roll-up per wet condition across boroughs (None if not observed)."""
    result = {}
    for cond in WET_CONDITIONS:
        s = by_borough[by_borough.weather_condition == cond]
        if s.empty:
            result[cond] = None
            continue
        total = s[list(ADDITIVE)].sum(min_count=1)
        total["weather_hours"] = s.weather_hours.max()  # sample size: the best-covered borough
        result[cond] = _changes(total.to_frame().T).iloc[0]
    return result
