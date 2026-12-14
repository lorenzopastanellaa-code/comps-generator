"""Curated reference data kept in YAML at the repo root, so a reviewer can read and challenge it.

* peers_overrides.yaml  - curated peer sets for companies the industry classification gets wrong (D-045)
* captive_finance.yaml  - companies whose consolidated debt includes a captive finance arm (D-047)
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PEER_OVERRIDES_FILE = ROOT / "peers_overrides.yaml"
CAPTIVE_FINANCE_FILE = ROOT / "captive_finance.yaml"


@dataclass(frozen=True)
class CuratedPeers:
    ticker: str                  # primary ticker of the target
    label: str                   # e.g. "Luxury peers"
    rationale: str
    peers: tuple[str, ...]
    case_study: str | None = None   # optional title of a one-click example in the app (D-057)


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected a mapping at the top level")
    return data


def parse_overrides(data: dict) -> dict[str, CuratedPeers]:
    """Ticker (primary and aliases, upper case) -> curated set. Validates every entry."""
    out: dict[str, CuratedPeers] = {}
    for ticker, entry in data.items():
        missing = [k for k in ("label", "rationale", "peers") if not entry.get(k)]
        if missing:
            raise ValueError(f"peers_overrides.yaml: {ticker} is missing {', '.join(missing)}")
        primary = str(ticker).upper()
        peers = tuple(dict.fromkeys(str(p).upper() for p in entry["peers"] if str(p).upper() != primary))
        cur = CuratedPeers(primary, str(entry["label"]), " ".join(str(entry["rationale"]).split()), peers,
                           str(entry["case_study"]).strip() if entry.get("case_study") else None)
        for key in [primary, *(str(a).upper() for a in entry.get("aliases", []))]:
            out[key] = cur
    return out


@lru_cache(maxsize=1)
def peer_overrides() -> dict[str, CuratedPeers]:
    return parse_overrides(_load_yaml(PEER_OVERRIDES_FILE))


def curated_peers_for(ticker: str | None) -> CuratedPeers | None:
    return peer_overrides().get((ticker or "").strip().upper())


def case_studies() -> list[CuratedPeers]:
    """Curated sets offered as one-click examples ('case_study' title in peers_overrides.yaml)."""
    seen: dict[str, CuratedPeers] = {}
    for cur in peer_overrides().values():
        if cur.case_study:
            seen.setdefault(cur.ticker, cur)
    return list(seen.values())


@lru_cache(maxsize=1)
def captive_finance() -> dict[str, str]:
    """Ticker (upper case) -> name of the captive finance arm."""
    return {str(k).upper(): str(v) for k, v in _load_yaml(CAPTIVE_FINANCE_FILE).items()}
