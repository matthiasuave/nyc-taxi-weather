"""Unit tests for app/sources.py: which data source the dashboard picks."""

import pandas as pd

from sources import SemanticLayerSource, SnapshotSource, first_available


def test_uses_the_warehouse_when_present(tmp_path):
    (tmp_path / "warehouse.duckdb").touch()
    (tmp_path / "snap.parquet").touch()
    live = SemanticLayerSource(tmp_path / "warehouse.duckdb")
    assert first_available([live, SnapshotSource(tmp_path / "snap.parquet")]) is live


def test_falls_back_to_the_snapshot_without_a_warehouse(tmp_path):
    pd.DataFrame({"pickup_borough": ["Bronx"]}).to_parquet(tmp_path / "snap.parquet")
    snapshot = SnapshotSource(tmp_path / "snap.parquet")
    chosen = first_available([SemanticLayerSource(tmp_path / "missing.duckdb"), snapshot])
    assert chosen is snapshot
    data = chosen.load()
    assert list(data.cells.pickup_borough) == ["Bronx"]
    assert data.sql_by_day_type == {}


def test_no_source_available(tmp_path):
    assert first_available([SemanticLayerSource(tmp_path / "x"), SnapshotSource(tmp_path / "y")]) is None
