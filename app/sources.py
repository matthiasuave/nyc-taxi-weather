"""Where the dashboard's data comes from.

The dashboard depends only on `MetricsSource`. Two implementations return the same columns:
  * SemanticLayerSource: live queries of the dbt semantic layer.
  * SnapshotSource: the parquet `make snapshot` wrote, for hosting without a warehouse.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import pandas as pd

import semantic


@dataclass(frozen=True)
class WeatherEffectData:
    cells: pd.DataFrame  # one row per (borough, hour of day, day type, weather condition)
    description: str  # shown on the page as the data source
    sql_by_day_type: dict[str, str] = field(default_factory=dict)  # live only
    comparison_sql: str = ""  # live only


class MetricsSource(Protocol):
    def available(self) -> bool: ...
    def load(self) -> WeatherEffectData: ...


@dataclass(frozen=True)
class SemanticLayerSource:
    db_path: Path

    def available(self) -> bool:
        return self.db_path.exists()

    def load(self) -> WeatherEffectData:
        cells, sql, comparison_sql, period = semantic.query_weather_effect(self.db_path)
        return WeatherEffectData(cells, f"dbt semantic layer over {self.db_path.name}, {period}", sql, comparison_sql)


@dataclass(frozen=True)
class SnapshotSource:
    path: Path

    def available(self) -> bool:
        return self.path.exists()

    def load(self) -> WeatherEffectData:
        return WeatherEffectData(pd.read_parquet(self.path), f"snapshot of the semantic-layer query ({self.path.name})")


def first_available(sources: list[MetricsSource]) -> MetricsSource | None:
    return next((s for s in sources if s.available()), None)
