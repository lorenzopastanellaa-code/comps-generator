"""Local SQLite key-value cache.

Repeated runs read from ./cache/comps_cache.sqlite instead of hitting the data provider again,
which keeps runs fast and avoids yfinance rate limits.

Values are stored as JSON with the UTC time they were written. A read is a hit only if the entry
is younger than the TTL (time-to-live); ``ttl=None`` means the entry never expires (used for
historical FX rates, which cannot change).
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_PATH = PROJECT_ROOT / "cache" / "comps_cache.sqlite"
DEFAULT_TTL = timedelta(hours=24)

_SENTINEL = object()


class Cache:
    """Tiny persistent cache: ``get(key)`` / ``set(key, value)`` with a TTL."""

    def __init__(self, path: Path | str = DEFAULT_CACHE_PATH, ttl: timedelta | None = DEFAULT_TTL):
        self.path = Path(path)
        self.ttl = ttl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS cache ("
                " key TEXT PRIMARY KEY, value TEXT NOT NULL, stored_at TEXT NOT NULL)"
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Commit on success and ALWAYS close (sqlite3's own context manager does not close)."""
        con = sqlite3.connect(self.path, timeout=30)
        try:
            with con:
                yield con
        finally:
            con.close()

    def get(self, key: str, ttl: timedelta | None | object = _SENTINEL) -> Any | None:
        """Return the cached value, or None if missing or older than the TTL."""
        ttl = self.ttl if ttl is _SENTINEL else ttl
        with self._connect() as con:
            row = con.execute("SELECT value, stored_at FROM cache WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        value, stored_at = row
        if ttl is not None:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(stored_at)
            if age > ttl:
                return None
        return json.loads(value)

    def set(self, key: str, value: Any) -> None:
        payload = json.dumps(value, default=str, allow_nan=False)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as con:
            con.execute(
                "INSERT OR REPLACE INTO cache (key, value, stored_at) VALUES (?, ?, ?)",
                (key, payload, now),
            )

    def delete(self, key: str) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM cache WHERE key = ?", (key,))

    def clear(self) -> None:
        with self._connect() as con:
            con.execute("DELETE FROM cache")


# --------------------------------------------------------------------------------------------
# DataFrame <-> JSON helpers (NaN becomes null; date columns are restored as Timestamps)
# --------------------------------------------------------------------------------------------

def _clean(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.isoformat()
    if hasattr(v, "item"):  # numpy scalar
        v = v.item()
        if isinstance(v, float) and math.isnan(v):
            return None
    return v


def df_to_json(df: pd.DataFrame | None) -> dict | None:
    if df is None or df.empty:
        return None
    return {
        "index": [str(i) for i in df.index],
        "columns": [c.isoformat() if isinstance(c, (pd.Timestamp, datetime)) else str(c) for c in df.columns],
        "data": [[_clean(v) for v in row] for row in df.itertuples(index=False, name=None)],
    }


def df_from_json(obj: dict | None, date_columns: bool = False) -> pd.DataFrame | None:
    if obj is None:
        return None
    columns = pd.to_datetime(obj["columns"]) if date_columns else obj["columns"]
    df = pd.DataFrame(obj["data"], index=obj["index"], columns=columns)
    # Restore numeric dtypes where possible (null -> NaN).
    for col in df.columns:
        converted = pd.to_numeric(df[col], errors="coerce")
        if converted.notna().sum() == df[col].notna().sum():
            df[col] = converted
    return df
