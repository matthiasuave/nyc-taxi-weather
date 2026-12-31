"""Unit tests for app/analysis.py, on small hand-made cells with hand-computed answers.

The comparison of each cell with its dry baseline is tested in dbt
(unit test `comparison_with_dry_baseline` on rpt_weather_effect_vs_dry). Here
the cells arrive with those comparison columns already filled in, and only the
filtering and summing are tested.
"""

import math

import pandas as pd
import pytest

import analysis


def cell(borough="Manhattan", hour=8, day="All days", cond="Snow", demand=80.0, demand_dry=100.0,
         fare_diff=0.0, tip_diff=0.0, trips=100, tip_trips=50, hours=10, dry_hours=10):
    return {
        "pickup_borough": borough, "hour_of_day": hour, "day_type": day, "weather_condition": cond,
        "avg_trips_per_hour": demand, "avg_trips_per_hour_dry": demand_dry,
        "fare_diff_x_trips": fare_diff * trips, "tip_diff_x_tip_trips": tip_diff * tip_trips,
        "trips": trips, "tip_eligible_trips": tip_trips,
        "borough_hours_observed": hours, "dry_hours_observed": dry_hours,
    }


def frame(*rows) -> pd.DataFrame:
    return pd.DataFrame(rows)


def by_borough(*rows, min_hours=1) -> pd.DataFrame:
    return analysis.effect_vs_dry_by_borough(frame(*rows), min_hours=min_hours)


# --------------------------------------------------------------------------- filter_cells


def test_filter_keeps_selected_boroughs_day_type_and_minimum_sample():
    df = frame(
        cell(borough="Manhattan", hours=5, cond="Dry"),
        cell(borough="Manhattan", hours=2),
        cell(borough="Queens", hours=5),
        cell(borough="Manhattan", hours=5, day="Weekend"),
    )
    out = analysis.filter_cells(df, boroughs=["Manhattan"], day_type="All days", min_hours=3)
    assert list(out.weather_condition) == ["Dry"]


# --------------------------------------------------------------------------- effect_vs_dry_by_borough


def test_demand_change_sums_cells_instead_of_averaging_their_changes():
    eff = by_borough(
        cell(hour=8, demand=60, demand_dry=100),
        cell(hour=9, demand=300, demand_dry=300),
    ).iloc[0]
    # (60 + 300) / (100 + 300) - 1 = -10%. Averaging the per-hour changes would give -20%.
    assert eff.demand_change == pytest.approx(-0.10)
    assert eff.weather_hours == 20


def test_a_thin_dry_baseline_removes_the_cell_from_the_comparison():
    eff = by_borough(
        cell(hour=8, demand=50, demand_dry=100, dry_hours=10),
        cell(hour=9, demand=500, demand_dry=100, dry_hours=2),  # baseline below the minimum
        min_hours=3,
    ).iloc[0]
    assert eff.demand_change == pytest.approx(-0.5)


def test_cells_without_a_dry_baseline_are_ignored():
    eff = by_borough(
        cell(hour=8, demand=60, demand_dry=100),
        cell(hour=3, demand=5, demand_dry=None, dry_hours=None),  # overnight storm, nothing to compare with
    ).iloc[0]
    assert eff.demand_change == pytest.approx(-0.40)
    assert eff.weather_hours == 10


def test_fare_change_is_trip_weighted_and_tip_change_is_tip_trip_weighted():
    eff = by_borough(
        cell(hour=8, cond="Light rain", fare_diff=2.0, tip_diff=0.05, trips=300, tip_trips=100),
        cell(hour=9, cond="Light rain", fare_diff=0.0, tip_diff=0.0, trips=100, tip_trips=300),
    ).iloc[0]
    assert eff.fare_change == pytest.approx((2 * 300 + 0 * 100) / 400)  # $1.50
    assert eff.tip_change_pp == pytest.approx(100 * (0.05 * 100 + 0 * 300) / 400)  # 1.25 pp


def test_dry_is_never_reported_as_an_effect():
    out = by_borough(cell(cond="Dry", demand=100), cell(cond="Snow"))
    assert set(out.weather_condition) == {"Snow"}


# --------------------------------------------------------------------------- headline


def test_headline_rolls_boroughs_up_by_summing_not_averaging():
    head = analysis.headline(by_borough(
        cell(borough="Manhattan", demand=700, demand_dry=1000, hours=6),
        cell(borough="Bronx", demand=20, demand_dry=10, hours=6),
    ))
    # Manhattan -30%, Bronx +100%. The city figure is (700 + 20) / (1000 + 10) - 1, not the mean (+35%).
    assert head["Snow"].demand_change == pytest.approx(720 / 1010 - 1)
    assert head["Snow"].weather_hours == 6


def test_headline_weights_fare_by_trips_across_boroughs():
    head = analysis.headline(by_borough(
        cell(borough="Manhattan", fare_diff=1.0, trips=900),
        cell(borough="Bronx", fare_diff=-3.0, trips=100),
    ))
    assert head["Snow"].fare_change == pytest.approx((900 - 300) / 1000)


def test_headline_has_every_wet_condition_and_none_when_unobserved():
    head = analysis.headline(by_borough(cell(cond="Dry"), cell(cond="Snow")))
    assert list(head) == analysis.WET_CONDITIONS
    assert head["Moderate rain"] is None and head["Light rain"] is None
    assert head["Snow"] is not None


def test_zero_tip_eligible_trips_gives_no_tip_change_rather_than_an_error():
    head = analysis.headline(by_borough(cell(tip_trips=0)))
    assert math.isnan(head["Snow"].tip_change_pp)


def test_no_tip_comparison_in_any_cell_gives_no_tip_change_not_zero():
    # The dry baseline had no tip-eligible trips, so dbt leaves the tip difference null.
    result = by_borough(cell(tip_diff=float("nan"), tip_trips=2))
    assert math.isnan(result.tip_change_pp.iloc[0])
    assert math.isnan(analysis.headline(result)["Snow"].tip_change_pp)
