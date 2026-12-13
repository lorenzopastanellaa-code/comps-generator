"""SQLite cache."""

from datetime import timedelta

import numpy as np
import pandas as pd

from comps.data.cache import Cache, df_from_json, df_to_json


def test_set_get(cache):
    cache.set("k", {"a": 1})
    assert cache.get("k") == {"a": 1}
    assert cache.get("missing") is None


def test_ttl_expiry(tmp_path):
    c = Cache(tmp_path / "c.sqlite", ttl=timedelta(seconds=-1))   # everything already expired
    c.set("k", 1)
    assert c.get("k") is None
    assert c.get("k", ttl=None) == 1                               # no-expiry read


def test_persists_across_instances(tmp_path):
    Cache(tmp_path / "c.sqlite").set("k", [1, 2])
    assert Cache(tmp_path / "c.sqlite").get("k") == [1, 2]


def test_dataframe_round_trip_with_nan_and_dates():
    cols = pd.to_datetime(["2026-09-30", "2026-06-30"])
    df = pd.DataFrame({cols[0]: [1.5, np.nan], cols[1]: [np.int64(3), 4.0]}, index=["A", "B"])
    back = df_from_json(df_to_json(df), date_columns=True)
    assert list(back.columns) == list(cols)
    assert back.loc["A", cols[0]] == 1.5
    assert np.isnan(back.loc["B", cols[0]])


def test_empty_dataframe_is_none():
    assert df_to_json(pd.DataFrame()) is None
    assert df_from_json(None) is None
