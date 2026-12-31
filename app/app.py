"""Streamlit page: how does weather affect taxi demand, fare and tip %, by borough and hour?

Layout and charts only. Data: sources.py. Filtering and sums: analysis.py.
"""

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))  # so the imports below work from any directory
import analysis
import semantic
from sources import MetricsSource, SemanticLayerSource, SnapshotSource, WeatherEffectData, first_available

# One colour per condition (analysis.CONDITIONS order), readable on light and dark
# themes and for colour-blind viewers. Dry, the baseline, is a dashed grey line.
COND_COLORS = ["#8c8c8c", "#338ced", "#e76624", "#c2378f", "#00a888"]
COND_DASHES = [[6, 4], [1, 0], [1, 0], [1, 0], [1, 0]]
NYC_BOROUGHS = ["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island"]
METRIC_LABELS = {
    "avg_trips_per_hour": "Demand (trips / hour)",
    "demand_index_vs_dry": "Demand index vs dry",
    "avg_fare": "Avg fare ($)",
    "tip_pct": "Tip % of fare",
}
METRIC_FORMATS = {"avg_trips_per_hour": ",.1~f", "demand_index_vs_dry": ".2f", "avg_fare": "$.2f", "tip_pct": ".1%"}

# Heatmap: red = fewer trips than dry, grey = same, blue = more. The grey differs
# from both page backgrounds, so "no change" never looks like "no data".
HEATMAP_COLORS = ["#c62f2f", "#8c8c8c", "#1f6fd0"]
INDEX_RANGE = (0.5, 2.0)  # log scale, so halving and doubling look equally strong
MIN_TRIPS_SOLID = 20  # fewer trips than this: drawn faded, the index is noisy

DEFINITIONS = (
    "**Definitions**\n"
    "- *Demand*: average pickups per hour in that weather (hours with 0 trips included).\n"
    "- *Index vs dry*: demand ÷ demand in dry hours at the same borough, hour of day and day type. "
    "*All days* combines the weekday and weekend comparisons, weighted by when the weather fell.\n"
    "- *Avg fare*: base fare before tips, tolls and surcharges; refunded/voided trips excluded.\n"
    "- *Tip %*: Σ tips ÷ Σ fare on card trips where the meter records tips."
)
CAVEATS = (
    "- **Small samples.** The three months have roughly 1,900 dry hours but only about 120 snow and 11 moderate rain hours. "
    "A few storms drive the snow numbers, so treat them as descriptive, not causal.\n"
    "- **Confounders.** Weather is correlated with season, holidays and events in this window. "
    "Comparing at the same hour of day and day type removes the daily cycle but not those.\n"
    "- **One weather point** for the whole city.\n"
    "- **Tips:** cash tips and rate-code-99 trips (tip never recorded) are excluded from tip %."
)


@st.cache_data(show_spinner="Querying the semantic layer…")
def load(_source: MetricsSource) -> WeatherEffectData:  # the leading _ keeps it out of the cache key
    return _source.load()


# --------------------------------------------------------------------------- sections


def sidebar(cells: pd.DataFrame) -> tuple[list[str], str, int]:
    with st.sidebar:
        st.header("Filters")
        all_boroughs = sorted(cells.pickup_borough.unique(), key=lambda b: (b not in NYC_BOROUGHS, b))
        boroughs = st.multiselect(
            "Pickup borough", all_boroughs, default=[b for b in NYC_BOROUGHS if b in all_boroughs]
        )
        day_type = st.radio("Days", semantic.DAY_TYPES, horizontal=True)
        min_hours = st.slider(
            "Min. hours observed per cell", 1, 20, 3,
            help="Snow and moderate rain are rare. Cells with fewer weather-hours than this are hidden.",
        )
        st.markdown(DEFINITIONS)
    return boroughs, day_type, min_hours


def signed_usd(x: float) -> str:
    """+$0.11 / -$1.31 / n/a"""
    return "n/a" if pd.isna(x) else f"{'-' if x < 0 else '+'}${abs(x):.2f}"


def headline_section(cells: pd.DataFrame, min_hours: int) -> None:
    by_borough = analysis.effect_vs_dry_by_borough(cells, min_hours=min_hours)
    st.subheader("Effect of weather vs dry hours (same borough, hour of day and day type)")
    for col, (cond, effect) in zip(st.columns(len(analysis.WET_CONDITIONS)), analysis.headline(by_borough).items()):
        if effect is None:
            col.metric(cond, "n/a")
            continue
        col.metric(f"{cond}: demand", f"{effect.demand_change:+.1%}", help=f"{effect.weather_hours:.0f} weather-hours observed")
        tip = "n/a" if pd.isna(effect.tip_change_pp) else f"{effect.tip_change_pp:+.2f} pp"
        col.caption(f"Avg fare {signed_usd(effect.fare_change)} · tip {tip}")

    table = by_borough.rename(columns={
        "pickup_borough": "Borough", "weather_condition": "Weather", "weather_hours": "Weather-hours",
        "demand_change": "Demand vs dry", "fare_change": "Avg fare vs dry ($)", "tip_change_pp": "Tip % vs dry (pp)",
    })
    st.dataframe(
        table[["Borough", "Weather", "Weather-hours", "Demand vs dry", "Avg fare vs dry ($)", "Tip % vs dry (pp)"]]
        .style.format({"Demand vs dry": "{:+.1%}", "Avg fare vs dry ($)": "{:+.2f}", "Tip % vs dry (pp)": "{:+.2f}"}),
        hide_index=True,
        width="stretch",
    )


def line_segments(cells: pd.DataFrame, metric: str) -> pd.DataFrame:
    """Rows sorted by hour, numbered by run of consecutive hours (`segment`).

    Each segment is drawn as its own line, so a missing hour breaks the line
    instead of drawing a trend across hours with no data.
    """
    keys = ["pickup_borough", "weather_condition"]
    data = cells[cells[metric].notna()].sort_values([*keys, "hour_of_day"])
    gap = data.groupby(keys).hour_of_day.diff().ne(1)  # True where a new run starts
    return data.assign(segment=gap.cumsum())


def hour_of_day_chart(cells: pd.DataFrame, metric: str) -> alt.FacetChart:
    fmt = METRIC_FORMATS[metric]
    return (
        alt.Chart(line_segments(cells, metric))
        .mark_line(point=True)
        .encode(
            x=alt.X("hour_of_day:O", title="Pickup hour of day"),
            order=alt.Order("hour_of_day:Q"),
            detail="segment:N",
            y=alt.Y(f"{metric}:Q", title=None, axis=alt.Axis(format=fmt)),
            color=alt.Color(
                "weather_condition:N",
                scale=alt.Scale(domain=analysis.CONDITIONS, range=COND_COLORS),
                title="Weather",
            ),
            strokeDash=alt.StrokeDash(  # same field and title as colour: one legend
                "weather_condition:N",
                scale=alt.Scale(domain=analysis.CONDITIONS, range=COND_DASHES),
                title="Weather",
            ),
            tooltip=[
                "pickup_borough", "hour_of_day", "weather_condition", "borough_hours_observed", "trips",
                alt.Tooltip(f"{metric}:Q", format=fmt),
            ],
        )
        .properties(height=220)
        .facet(facet=alt.Facet("pickup_borough:N", title=None, sort=NYC_BOROUGHS), columns=2)
        .resolve_scale(y="independent")
    )


def heatmap_cells(cells: pd.DataFrame, condition: str, boroughs: list[str]) -> pd.DataFrame:
    """Every selected borough x hour 0-23 for one condition; missing cells are kept as "no data"."""
    grid = pd.MultiIndex.from_product([boroughs, range(24)], names=["pickup_borough", "hour_of_day"]).to_frame(index=False)
    cols = ["pickup_borough", "hour_of_day", "demand_index_vs_dry", "trips", "borough_hours_observed"]
    out = grid.merge(cells.loc[cells.weather_condition == condition, cols], how="left")
    return out.assign(
        has_index=out.demand_index_vs_dry.notna(),
        index_shown=out.demand_index_vs_dry.clip(*INDEX_RANGE),  # for colour; tooltips show the real value
        thin=out.trips < MIN_TRIPS_SOLID,
    )


def demand_heatmap(cells: pd.DataFrame, condition: str, boroughs: list[str]) -> alt.LayerChart:
    data = heatmap_cells(cells, condition, boroughs)
    # paddingInner leaves gaps between cells that show the page background.
    base = alt.Chart(data).encode(
        x=alt.X("hour_of_day:O", title="Pickup hour of day", scale=alt.Scale(domain=list(range(24)), paddingInner=0.08)),
        y=alt.Y("pickup_borough:N", title=None, scale=alt.Scale(domain=boroughs, paddingInner=0.08)),
    )
    no_data = base.transform_filter("!datum.has_index").mark_rect(
        fillOpacity=0, stroke="#8a8a8a", strokeDash=[3, 3], strokeWidth=1
    ).encode(tooltip=[alt.Tooltip("pickup_borough:N", title="Borough"), alt.Tooltip("hour_of_day:O", title="Hour")])
    values = base.transform_filter("datum.has_index").mark_rect().encode(
        color=alt.Color(
            "index_shown:Q",
            scale=alt.Scale(
                type="log", domain=list(INDEX_RANGE), domainMid=1, range=HEATMAP_COLORS, interpolate="lab"
            ),
            legend=alt.Legend(values=[0.5, 0.75, 1, 1.5, 2], format=".2~f"),
            title="Index (1 = dry)",
        ),
        opacity=alt.condition("datum.thin", alt.value(0.35), alt.value(1.0)),
        tooltip=[
            alt.Tooltip("pickup_borough:N", title="Borough"),
            alt.Tooltip("hour_of_day:O", title="Hour"),
            alt.Tooltip("demand_index_vs_dry:Q", title="Index vs dry", format=".2f"),
            alt.Tooltip("trips:Q", title="Trips"),
            alt.Tooltip("borough_hours_observed:Q", title="Weather-hours"),
        ],
    )
    return alt.layer(no_data, values).properties(height=40 * max(len(boroughs), 1))


HEATMAP_NOTE = (
    "Red: fewer trips than in dry weather at the same borough, hour and day type; blue: more. "
    f"Colours are capped at {INDEX_RANGE[0]:g} and {INDEX_RANGE[1]:g}; hover for the exact value. "
    f"**Faded:** fewer than {MIN_TRIPS_SOLID} trips in the cell, so the index is noisy. "
    "**Dashed outline:** no data (this weather never occurred at that hour, or below the minimum hours)."
)


def details_section(cells: pd.DataFrame, sql: str | None, comparison_sql: str) -> None:
    with st.expander("Caveats"):
        st.markdown(CAVEATS)
    with st.expander("SQL generated by the semantic layer"):
        if sql:
            st.caption("MetricFlow compiled this from the metric definitions in dbt/models/semantic/semantic_models.yml.")
            st.code(sql, language="sql")
            st.caption("Comparison of each cell with its dry baseline (from gold.rpt_weather_effect_vs_dry):")
            st.code(comparison_sql, language="sql")
        else:
            st.caption("Not available when reading the snapshot.")
    with st.expander("Data"):
        st.dataframe(cells, hide_index=True, width="stretch")


# --------------------------------------------------------------------------- page


def main(sources: list[MetricsSource]) -> None:
    st.set_page_config(page_title="NYC taxis × weather", layout="wide")
    source = first_available(sources)
    if source is None:
        st.error("No data found. Run `make pipeline` first.")
        st.stop()
    data = load(source)

    st.title("How does weather affect NYC yellow taxi demand, fares and tips?")
    st.caption(
        f"Source: {data.description}. Hourly weather from one point in lower Manhattan (Open-Meteo); "
        "trips from NYC TLC, by pickup borough and pickup hour."
    )
    boroughs, day_type, min_hours = sidebar(data.cells)
    cells = analysis.filter_cells(data.cells, boroughs=boroughs, day_type=day_type, min_hours=min_hours)
    if cells.empty:
        st.warning("No data for these filters.")
        st.stop()

    headline_section(cells, min_hours)

    st.subheader("By hour of day")
    metric = st.radio("Metric", list(METRIC_LABELS), format_func=METRIC_LABELS.get, horizontal=True)
    st.altair_chart(hour_of_day_chart(cells, metric), width="stretch")

    st.subheader("Demand index vs dry: borough × hour of day")
    condition = st.selectbox("Weather condition", analysis.WET_CONDITIONS, index=analysis.WET_CONDITIONS.index("Snow"))
    rows = [b for b in NYC_BOROUGHS if b in boroughs] + sorted(set(boroughs) - set(NYC_BOROUGHS))
    st.altair_chart(demand_heatmap(cells, condition, rows), width="stretch")
    st.caption(HEATMAP_NOTE)

    details_section(cells, data.sql_by_day_type.get(day_type), data.comparison_sql)


main([SemanticLayerSource(semantic.DEFAULT_DB_PATH), SnapshotSource(semantic.SNAPSHOT)])
