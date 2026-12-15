"""Find and rank comparable companies: business model first, classification second.

Two stages (D-051). Each step is recorded in the funnel so the user can see why the list looks as it does.

Stage 1, candidate pool (no market-data calls, so it can look widely):
  1. Universe: one primary listing per company (peers/universe.py), region filter, the target and
     user exclusions removed, a loose size pre-filter on financedatabase size buckets.
  2. Scope: the target's sector plus "adjacent" sectors where business models often cross
     (ADJACENT_SECTORS, e.g. Consumer Discretionary <-> Consumer Staples).
  3. Three routes into the pool, each tagged so the user sees how a candidate was found:
       description  the companies whose business description is closest to the target's
                    (sentence-embedding cosine similarity, peers/embeddings.py);
       industry     same industry / industry group, closest descriptions first;
       peer-of-peer description neighbours of the target's closest neighbours.
     The pool is capped at ``max_screen`` by a pre-score (description + classification).

Stage 2, screen and score (one market-data call per pool member):
  4. Live market cap in USD, relaxed size band (default 0.1x-10x the target). For the largest
     companies the lower edge is capped at an absolute floor (``size_floor_usd``): 0.1x a $3tn
     company is $300bn, which only a handful of companies clear (D-055). A candidate whose market
     cap cannot be reconciled with price x shares is listed in the funnel but not scored (D-054).
  5. Similarity score (0-100), shown component by component (SCORE_COMPONENTS):
        business     description similarity, scaled per target (1 = as close as its nearest
                     neighbour, 0 = the median company in scope)
        classification  same industry 1 / industry group 0.6 / sector 0.3 / adjacent sector 0
        margin       EBITDA margin gap, 0 at ``margin_tolerance``
        growth       revenue growth gap, 0 at ``growth_tolerance``
        size         log distance in market cap, 0 at the band edge
     A missing metric scores 0 for that component (we don't reward what we can't verify).
     Weights were tuned on the benchmark's tuning split and checked on its hold-out (D-052).
  6. Manual overrides: ``include`` adds peers regardless of filters ("manually added"), ``exclude``
     removes them. A curated peer set (peers_overrides.yaml) is only used when explicitly requested.

Run ``python -m comps.peers.select RACE.MI --top 15`` to print the ranking.
"""

from __future__ import annotations

import argparse
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from comps.data.fetch import DataProvider, YFinanceProvider
from comps.data.fx import FxError, FxProviderError, FxProvider, YFinanceFxProvider, get_fx_rate
from comps.data.models import ScreeningData
from comps.peers.embeddings import DescriptionIndex
from comps.peers.ownership import Party, holding_of, holding_parent_of, ownership_link, same_business
from comps.reference import CuratedPeers
from comps.peers.universe import (
    SUFFIX_RANK,
    MARKET_CAP_ORDER,
    MARKET_CAP_BUCKETS_USD,
    REGION_CHOICES,
    Universe,
    filter_region,
    load_universe,
    normalize_name,
    size_buckets_for,
    suffix_of,
)

LEVELS = ("industry", "industry_group", "sector")
LEVEL_LABEL = {"industry": "Industry", "industry_group": "Industry group", "sector": "Sector",
               "adjacent": "Adjacent sector", None: "Other sector"}

# Credit for sharing a classification level (0-1), multiplied by the classification weight.
CLASS_CREDIT = {"industry": 1.0, "industry_group": 0.6, "sector": 0.3, "adjacent": 0.0, None: 0.0}

# Sectors whose business models often overlap: pairs that GICS itself has moved companies between
# (2018 media/internet reshuffle, 2023 retail and payments changes) or where the same products are
# sold under different labels (branded consumer goods, electronics vs. equipment). Symmetric.
ADJACENT_SECTORS: dict[str, tuple[str, ...]] = {
    "Consumer Discretionary": ("Consumer Staples", "Communication Services", "Industrials"),
    "Consumer Staples": ("Consumer Discretionary", "Health Care"),
    "Communication Services": ("Information Technology", "Consumer Discretionary"),
    "Information Technology": ("Communication Services", "Industrials", "Financials"),
    "Industrials": ("Materials", "Information Technology", "Consumer Discretionary"),
    "Materials": ("Industrials", "Energy"),
    "Energy": ("Utilities", "Materials"),
    "Utilities": ("Energy",),
    "Financials": ("Real Estate", "Information Technology"),
    "Real Estate": ("Financials",),
    "Health Care": ("Consumer Staples",),
}

# Score components in display order: (column, short label, what it measures).
SCORE_COMPONENTS = (
    ("pts_business", "Business", "business-description similarity"),
    ("pts_class", "Classification", "industry / industry group / sector match"),
    ("pts_margin", "Margin", "EBITDA margin similarity"),
    ("pts_growth", "Growth", "revenue growth similarity"),
    ("pts_size", "Size", "market cap closeness (log scale)"),
)


class PeerSelectionError(Exception):
    pass


class ProviderUnavailable(PeerSelectionError):
    """The provider refused or failed the screen, distinct from an unknown ticker."""


@dataclass(frozen=True)
class ScoreWeights:
    """Points for a perfect match on each component; they add up to 100 (tuned, D-052)."""
    business: float = 42.0       # grid point 40/10/20/5/20, rescaled to 100 and rounded (D-052)
    classification: float = 11.0
    margin: float = 21.0
    growth: float = 5.0
    size: float = 21.0

    @property
    def total(self) -> float:
        return self.business + self.classification + self.margin + self.growth + self.size


DEFAULT_SIZE_BAND = (0.1, 10.0)


@dataclass(frozen=True)
class PeerConfig:
    size_band: tuple[float, float] = DEFAULT_SIZE_BAND   # peer market cap / target market cap
    size_floor_usd: float = 50e9                   # with the default band, the lower edge in USD is
                                                   # never above this, so mega caps have peers (D-055)
    size_min_candidates: int = 0                   # experiment, off by default. 0 = the fixed floor above.
                                                   # N > 0: where the floor applies, lower the edge from
                                                   # 0.1x only until N candidates pass, never below the floor
    region: str = "Global"
    min_peers: int = 10                            # warn when fewer candidates than this pass
    top_n: int = 15
    growth_tolerance: float = 0.20                 # 20pp gap -> 0 growth points
    margin_tolerance: float = 0.20                 # 20pp gap -> 0 margin points
    pool_description: int = 100                    # route 1: closest descriptions in scope
    pool_industry: int = 40                        # route 2: same industry (closest descriptions first)
    pool_group: int = 20                           #          same industry group
    pool_seeds: int = 10                           # route 3: neighbours of the closest few ...
    pool_seed_neighbours: int = 8                  #          ... this many each
    max_screen: int = 150                          # cap on market-data calls per selection
    bucket_slack: float = 2.0                      # pre-filter tolerance on stale size buckets
    workers: int = 6
    weights: ScoreWeights = field(default_factory=ScoreWeights)

    def __post_init__(self):
        lo, hi = self.size_band
        if not 0 < lo < 1 < hi:
            raise ValueError("size_band must be (lower < 1 < upper), e.g. (0.1, 10.0)")
        if self.region not in REGION_CHOICES:
            raise ValueError(f"region must be one of {REGION_CHOICES}")
        if self.size_min_candidates < 0:
            raise ValueError("size_min_candidates must be 0 (fixed floor) or a positive number of candidates")


@dataclass
class TargetProfile:
    ticker: str
    name: str
    country: str | None
    sector: str
    industry_group: str
    industry: str
    company_key: str
    screening: ScreeningData
    market_cap_usd: float
    symbol: str = ""          # primary listing in the universe (RACE -> RACE.MI); descriptions are keyed on it


def _floor_note(mode: str, lo_x: float, target_cap: float, edge: float, floor: float, n: int, count: int) -> str:
    """Plain-words note for the adaptive size floor (size_min_candidates > 0)."""
    if mode == "adaptive":
        return (f"size floor applied: lower edge lowered from {lo_x:g}x (${target_cap * lo_x / 1e9:,.0f}bn) to "
                f"${edge / 1e9:,.0f}bn, the level at which {n} candidates pass (never below ${floor / 1e9:,.0f}bn)")
    return f"size floor applied: lower edge ${edge / 1e9:,.0f}bn (limit); only {count} candidates pass"


@dataclass
class PeerSelection:
    target: TargetProfile
    candidates: pd.DataFrame          # every candidate that passed, scored, best first
    funnel: list[dict]                # step, count, detail
    config: PeerConfig
    as_of: date
    warnings: list[str] = field(default_factory=list)
    curated: CuratedPeers | None = None   # set when a curated peer set was explicitly requested (D-045)
    uses_descriptions: bool = False
    pool: "Pool | None" = None            # stage-1 pool (diagnostics: benchmark, tuning)
    prefiltered: frozenset = frozenset()  # symbols that passed the region and size pre-filter
    band_usd: tuple[float, float] = (0.0, 0.0)   # size band actually applied, in USD
    size_floor_applied: bool = False      # True when size_floor_usd replaced the lower edge (D-055)
    unreliable: tuple[str, ...] = ()      # in band, but market cap not reliable: not scored (D-054)
    size_edge_mode: str = "fixed"         # how the lower edge was set when the floor applied:
                                          # "fixed" (floor), "adaptive" (lowered until N pass), "limit" (N not reached)
    size_edge_count: int = 0              # candidates that pass at the applied edge (automatic ones)
    related: dict = field(default_factory=dict)   # ticker -> why it is not independent of the target (D-065):
                                          # only peers kept on the user's explicit request (manual, curated)

    recorded: bool = False

    @property
    def band_x(self) -> tuple[float, float]:
        """The applied size band as multiples of the target's market cap."""
        m = self.target.market_cap_usd
        return (self.band_usd[0] / m, self.band_usd[1] / m) if m else self.config.size_band

    @property
    def size_floor_note(self) -> str:
        """'size floor applied: ...' when the absolute floor replaced the lower band edge, else ''."""
        if not self.size_floor_applied:
            return ""
        lo_x = self.config.size_band[0]
        if self.size_edge_mode != "fixed":
            return _floor_note(self.size_edge_mode, lo_x, self.target.market_cap_usd, self.band_usd[0],
                               self.config.size_floor_usd, self.config.size_min_candidates, self.size_edge_count)
        return (f"size floor applied: lower edge ${self.band_usd[0] / 1e9:,.0f}bn instead of "
                f"${self.target.market_cap_usd * lo_x / 1e9:,.0f}bn ({lo_x:g}x the target), so that the "
                "largest companies still have a peer pool")

    def top(self, n: int | None = None) -> pd.DataFrame:
        """Manual inclusions first (always kept), then the best scores up to n rows.

        With a curated peer set, the default list is the curated peers (plus manual additions),
        whatever n is: the curation is the judgment, the score only ranks the extra candidates.
        """
        n = n or self.config.top_n
        manual = self.candidates[self.candidates["manual"]]
        if self.curated is not None:
            curated = self.candidates[self.candidates["curated"] & ~self.candidates["manual"]]
            return pd.concat([manual, curated])
        auto = self.candidates[~self.candidates["manual"]]
        return pd.concat([manual, auto.head(max(n - len(manual), 0))])

    @property
    def peer_tickers(self) -> list[str]:
        return list(self.top().index)


# ============================================================================================
# Scoring (pure functions)
# ============================================================================================

def match_level(candidate: pd.Series | dict, target: TargetProfile) -> str | None:
    """Finest classification level shared with the target; 'adjacent' for an adjacent sector."""
    for level in LEVELS:
        if candidate.get(level) is not None and candidate.get(level) == getattr(target, level):
            return level
    if candidate.get("sector") in ADJACENT_SECTORS.get(target.sector, ()):
        return "adjacent"
    return None


def size_closeness(ratio: float, band: tuple[float, float]) -> float:
    """1.0 when the same size as the target, falling (on a log scale) to 0.0 at the band edge.

    Log scale because size is multiplicative: 2x bigger and 2x smaller are equally far.
    """
    lo, hi = band
    if ratio <= 0:
        return 0.0
    edge = math.log(hi) if ratio >= 1 else math.log(1 / lo)
    return max(0.0, 1.0 - abs(math.log(ratio)) / edge)


def gap_closeness(a: float | None, b: float | None, tolerance: float) -> float | None:
    """1.0 for identical values, 0.0 at a gap >= tolerance. None if either is missing."""
    if a is None or b is None or (isinstance(a, float) and math.isnan(a)) or (isinstance(b, float) and math.isnan(b)):
        return None
    return max(0.0, 1.0 - abs(a - b) / tolerance)


def business_closeness(sim: float | None, low: float, high: float) -> float | None:
    """Description similarity rescaled for this target: 0 at `low` (median company in scope),
    1 at `high` (the target's closest description). None when a description is missing.

    Raw cosine levels differ by industry (bank descriptions all sound alike), so a fixed scale would
    favour some industries; rescaling per target compares a candidate with the target's own neighbours.
    """
    if sim is None or (isinstance(sim, float) and math.isnan(sim)) or high <= low:
        return None
    return min(1.0, max(0.0, (sim - low) / (high - low)))


def score_candidate(
    business: float | None,
    level: str | None,
    size_ratio: float,
    growth: float | None,
    margin: float | None,
    target_growth: float | None,
    target_margin: float | None,
    config: PeerConfig,
    band: tuple[float, float] | None = None,
) -> dict[str, float]:
    """Points per component. `band` = the size band actually applied (it differs from
    config.size_band when the absolute size floor widened the lower edge, D-055)."""
    w = config.weights
    g = gap_closeness(growth, target_growth, config.growth_tolerance)
    m = gap_closeness(margin, target_margin, config.margin_tolerance)
    pts = {
        "pts_business": 0.0 if business is None else w.business * business,
        "pts_class": w.classification * CLASS_CREDIT.get(level, 0.0),
        "pts_margin": 0.0 if m is None else w.margin * m,
        "pts_growth": 0.0 if g is None else w.growth * g,
        "pts_size": w.size * size_closeness(size_ratio, band or config.size_band),
    }
    pts["score"] = sum(pts.values())
    return pts


def _pct(v: float | None) -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.0%}"


def rationale(level, ratio, growth, margin, target: TargetProfile, cand: pd.Series | dict,
              business: float | None = None, route: str = "") -> str:
    what = {
        "industry": f"same industry ({target.industry})",
        "industry_group": f"same industry group ({target.industry_group}), industry {cand.get('industry')}",
        "sector": f"same sector ({target.sector}), industry {cand.get('industry')}",
        "adjacent": f"adjacent sector ({cand.get('sector')}), industry {cand.get('industry')}",
        None: f"other sector ({cand.get('sector')})",
    }[level]
    tg, tm = target.screening.revenue_growth, target.screening.ebitda_margin
    biz = "" if business is None else f"business description {business:.0%} as close as its nearest; "
    found = f"; found via {route}" if route else ""
    return (f"{biz}{what}; {ratio:.2f}x target size; growth {_pct(growth)} vs {_pct(tg)}; "
            f"EBITDA margin {_pct(margin)} vs {_pct(tm)}{found}")


# ============================================================================================
# Stage 1: candidate pool (pure, no market-data calls)
# ============================================================================================

@dataclass
class Pool:
    symbols: list[str]                     # pool members, best pre-score first, at most max_screen
    routes: dict[str, list[str]]           # symbol -> routes that found it
    sims: dict[str, float]                 # raw description similarity to the target
    sim_low: float = 0.0                   # calibration of business_closeness
    sim_high: float = 1.0
    counts: dict[str, int] = field(default_factory=dict)


def _bucket_distance(df: pd.DataFrame, target_bucket: int) -> pd.Series:
    return df["market_cap_category"].map(lambda b: abs(MARKET_CAP_ORDER.index(b) - target_bucket)
                                         if b in MARKET_CAP_ORDER else 9)


def build_pool(t: TargetProfile, base: pd.DataFrame, descriptions: DescriptionIndex | None,
               config: PeerConfig) -> Pool:
    """Candidate pool from the size/region-filtered universe `base` (target already removed)."""
    target_bucket = MARKET_CAP_ORDER.index(_bucket_of(t.market_cap_usd))
    scope = base[base["sector"].isin((t.sector,) + ADJACENT_SECTORS.get(t.sector, ()))]
    routes: dict[str, list[str]] = {}

    def add(syms, route):
        for s in syms:
            routes.setdefault(s, [])
            if route not in routes[s]:
                routes[s].append(route)

    sims_all = descriptions.similarities(t.symbol) if descriptions is not None else None
    sims: dict[str, float] = {}
    low, high = 0.0, 1.0
    if sims_all is not None:
        in_scope = sims_all.reindex(scope.index).dropna()
        if len(in_scope) >= 2:
            low = float(in_scope.median())
            high = float(in_scope.max())
        # Route 1: closest business descriptions within the sector and adjacent sectors.
        add(in_scope.nlargest(config.pool_description).index, "description")
        # Route 3: peer-of-peers, the closest descriptions to the target's closest neighbours.
        for seed in in_scope.nlargest(config.pool_seeds).index:
            nb = descriptions.similarities(seed)
            if nb is None:
                continue
            nb = nb.reindex(scope.index).dropna().drop(seed, errors="ignore")
            add(nb.nlargest(config.pool_seed_neighbours).index, "peer-of-peer")
        sims = sims_all.reindex(base.index).dropna().to_dict()

    # Route 2: same industry / industry group, closest descriptions (else closest size bucket) first.
    def ranked(df: pd.DataFrame) -> pd.Index:
        if sims:
            return df.assign(_s=df.index.map(lambda x: sims.get(x, -1.0))).sort_values("_s", ascending=False).index
        return _bucket_distance(df, target_bucket).sort_values(kind="stable").index

    same_ind = base[base["industry"] == t.industry]
    add(ranked(same_ind)[: config.pool_industry], "industry")
    same_grp = base[(base["industry_group"] == t.industry_group) & (base["industry"] != t.industry)]
    add(ranked(same_grp)[: config.pool_group], "industry group")
    if not sims:   # no descriptions: fall back to the rest of the sector, closest size first
        same_sec = scope[(scope["sector"] == t.sector) & (scope["industry_group"] != t.industry_group)]
        add(ranked(same_sec)[: config.pool_description], "sector")

    # Cap with a pre-score built only from what is known before any market-data call.
    w = config.weights

    def prescore(sym: str) -> float:
        row = base.loc[sym]
        b = business_closeness(sims.get(sym), low, high) if sims else None
        return (w.business * (b or 0.0) + w.classification * CLASS_CREDIT.get(match_level(row, t), 0.0)
                - 0.01 * _bucket_distance(base.loc[[sym]], target_bucket).iloc[0])

    ordered = sorted(routes, key=prescore, reverse=True)
    counts = {r: sum(r in v for v in routes.values()) for r in
              ("description", "industry", "industry group", "peer-of-peer", "sector")}
    return Pool(ordered[: config.max_screen], routes, sims, low, high,
                {**{k: v for k, v in counts.items() if v}, "union": len(ordered)})


# ============================================================================================
# Stage 2: screening and scoring
# ============================================================================================

class _UsdConverter:
    """Converts market caps to USD at one date, one FX lookup per currency."""

    def __init__(self, fx_provider: FxProvider, as_of: date):
        self.fx_provider, self.as_of, self.rates = fx_provider, as_of, {}

    def __call__(self, amount: float | None, ccy: str | None) -> float | None:
        if amount is None or not ccy:
            return None
        if ccy not in self.rates:
            try:
                self.rates[ccy] = get_fx_rate(ccy, "USD", self.as_of, self.fx_provider).rate
            except FxProviderError:
                raise
            except FxError:
                self.rates[ccy] = None
        rate = self.rates[ccy]
        return None if rate is None else amount * rate


def _bucket_of(mcap_usd: float) -> str:
    for b, (lo, hi) in MARKET_CAP_BUCKETS_USD.items():
        if lo <= mcap_usd < hi:
            return b
    return "Mega Cap"


def _screen_many(provider: DataProvider, tickers: list[str], workers: int,
                 progress: Callable[[str], None] | None = None) -> dict[str, ScreeningData | None]:
    """Screening data for many tickers in parallel. `progress` is called from the CALLING thread (a UI
    can only be updated from there) with a short status line as results come in."""
    def one(t):
        try:
            return t, provider.screen(t)
        except Exception:
            return t, None

    if not tickers:
        return {}
    out, n = {}, len(tickers)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for i, (t, scr) in enumerate(pool.map(one, tickers), 1):
            out[t] = scr
            if progress is not None and (i == n or i % 10 == 0):
                progress(f"Reading market data {i:,}/{n:,}…")
    return out


# Words that only say HOW a company is organised, on top of the ones normalize_name already drops
# (Inc, Corporation, Limited, Holdings, Group ...). "Restaurant Brands International Inc." and
# "Restaurant Brands International Limited Partnership" are one business with two listed lines.
# Deliberately NOT here: "trust" (REIT and bank names), "international", place names (India, USA):
# a listed subsidiary such as "Hyundai Motor India" must stay a company of its own.
_PARTNERSHIP_FORMS = {"partnership", "partnerships", "lp", "llp", "lllp", "llc", "ulc"}


def _company_key(name: str | None, country) -> str:
    """Name without legal-form words + country: two lines with the same key are the same company."""
    words = [w for w in normalize_name(name).split() if w not in _PARTNERSHIP_FORMS]
    return " ".join(words) + "|" + str(country)


def _dedupe_live(passing: dict, companies: pd.DataFrame, target_key: str | None = None) -> tuple[dict, list[str]]:
    """Second dedup pass on the provider's CURRENT company name.

    financedatabase can keep a stale ticker under an old name (DAI.F 'Daimler AG' is today's
    Mercedes-Benz Group, also present as MBG.DE). The live name exposes the duplicate.
    Keeps the listing with the best venue rank (.DE over .F), then the shorter ticker.

    A further pass merges names that differ only by a partnership form (Inc vs Limited
    Partnership) in the same country and keeps the line with the larger market cap.
    `target_key` (from _company_key) drops a line that is the target company itself.
    """
    groups: dict[str, list[str]] = {}
    for sym, (scr, _) in passing.items():
        key = normalize_name(scr.name or sym) + "|" + str(companies.at[sym, "country"])
        groups.setdefault(key, []).append(sym)
    keep, dropped = {}, []
    for syms in groups.values():
        syms.sort(key=lambda s: (SUFFIX_RANK.get(suffix_of(s) or "", 0), len(s), s))
        keep[syms[0]] = passing[syms[0]]
        dropped += [f"{d} (= {syms[0]})" for d in syms[1:]]

    # same company under a different legal form: keep the larger line
    forms: dict[str, list[str]] = {}
    for sym, (scr, _) in keep.items():
        forms.setdefault(_company_key(scr.name or sym, companies.at[sym, "country"]), []).append(sym)
    final = {}
    for key, syms in forms.items():
        if target_key and key == target_key:
            dropped += [f"{d} (= the target company)" for d in syms]
            continue
        syms.sort(key=lambda s: (-keep[s][1], len(s), s))
        final[syms[0]] = keep[syms[0]]
        dropped += [f"{d} (= {syms[0]})" for d in syms[1:]]
    return {s: keep[s] for s in keep if s in final}, dropped


def _name_frequency(universe: Universe):
    """phrase -> how many companies in the universe carry it in their name (whole words).

    Used by the ownership check to tell a brand family ("unilever": 3 companies) from a generic word
    ("international": 900). The normalised names are built once per universe and kept on it.
    """
    def count(phrase: str) -> int:
        padded = getattr(universe, "_padded_names", None)
        if padded is None:
            padded = " " + universe.companies["name"].map(normalize_name) + " "
            try:
                universe._padded_names = padded
            except AttributeError:
                pass
        return int(padded.str.contains(f" {phrase} ", regex=False).sum())
    return count


def _party(sym: str, scr: ScreeningData, companies: pd.DataFrame, cap_usd: float | None) -> Party:
    """A screened company as the ownership rules see it (market cap in USD so sizes compare)."""
    known = sym in companies.index
    return Party(sym, scr.name or (companies.at[sym, "name"] if known else sym),
                 companies.at[sym, "country"] if known else None, scr.insiders_held, scr.parent_name,
                 scr.revenue, scr.ebitda, scr.financial_currency, cap_usd)


def _ownership_check(passing: dict, screened: dict, target: Party, companies: pd.DataFrame, usd,
                     name_frequency) -> tuple[dict, list[str], dict]:
    """Drop candidates that are not independent companies (D-065); returns (kept, notes, every screened party).

    1. Tied to the target by ownership: its listed subsidiary, its parent, or its holding company.
    2. A holding company of ANOTHER screened company (whether or not that one is in the size band):
       both report the same business, or the holding is named as the parent and has no revenue of its
       own, so only the operating company can be a peer. Two lines of the same company (same name)
       are never treated as holding and asset.
    """
    everyone = {s: _party(s, scr, companies, usd(scr.market_cap, scr.currency))
                for s, scr in screened.items() if scr is not None and scr.market_cap is not None}
    kept, notes = {}, []
    for sym, value in passing.items():
        me = everyone.get(sym) or _party(sym, value[0], companies, value[1])
        why = ownership_link(me, target, name_frequency)
        if why is None:
            my_name = normalize_name(me.name)
            for other_sym, other in everyone.items():
                if other_sym == sym or normalize_name(other.name) == my_name:
                    continue
                if same_business(me, other) and holding_of(me, other) is me:
                    why = (f"holding company of {other_sym}: both report the same revenue, so its business is "
                           "its stake in that company and its enterprise value counts the rest at book value")
                    break
                if holding_parent_of(me, other):
                    why = (f"holding company of {other_sym}: the data provider names it as that company's "
                           "parent and it reports no revenue of its own, so its value is its stake")
                    break
        if why is None:
            kept[sym] = value
        else:
            notes.append(f"{sym} ({why})")
    return kept, notes, everyone


# A holding company that consolidates a listed business is itself closely held (the controlling family
# or group owns the vehicle): only such top-ranked candidates trigger the extra look-up below.
HOLDING_LOOKUP_INSIDERS = 0.50
HOLDING_LOOKUP_MAX = 5          # extra market-data calls per such candidate, at most


def _possible_operating_companies(sym: str, companies: pd.DataFrame, seen: set[str], limit: int) -> list[str]:
    """Where the operating company of a holding would be found if it was not screened: same country,
    same industry, at least the same size bucket (the operating company is worth more than its holding)."""
    if sym not in companies.index:
        return []
    row = companies.loc[sym]
    rank = MARKET_CAP_ORDER.index(row["market_cap_category"]) if row["market_cap_category"] in MARKET_CAP_ORDER else 0
    same = companies[(companies["country"] == row["country"]) & (companies["industry"] == row["industry"])
                     & ~companies.index.isin(seen) & (companies["company_key"] != row["company_key"])]
    ranks = same["market_cap_category"].map(lambda b: MARKET_CAP_ORDER.index(b) if b in MARKET_CAP_ORDER else -1)
    same = same[ranks >= rank]
    order = ranks[same.index].sort_values(ascending=False, kind="stable").index
    return list(order[:limit])


def _drop_top_holdings(rows: list[dict], n: int, everyone: dict, companies: pd.DataFrame, provider: DataProvider,
                       usd, workers: int) -> tuple[list[dict], list[str]]:
    """Second holding-company pass, for the peers that would actually be shown (D-065).

    The first pass only sees companies in the candidate pool. A holding can enter a pool that its
    operating company is not in (Christian Dior SE in a household-products screen, without LVMH). So
    for each candidate in the top n that is closely held, the few companies that could be its operating
    company are looked up (at most HOLDING_LOOKUP_MAX calls each) and the same-revenue test is run.
    Repeats while a removal brings a new candidate into the top n.
    """
    notes, checked = [], set()
    key = lambda r: (-r["score"], abs(math.log(r["size_x"])) if r["size_x"] > 0 else 0.0)   # noqa: E731
    while True:
        todo = [r for r in sorted(rows, key=key)[:n] if r["ticker"] not in checked
                and (everyone[r["ticker"]].insiders_held or 0.0) >= HOLDING_LOOKUP_INSIDERS]
        if not todo:
            return rows, notes
        for r in todo:
            sym = r["ticker"]
            checked.add(sym)
            me = everyone[sym]
            extra = _possible_operating_companies(sym, companies, set(everyone), HOLDING_LOOKUP_MAX)
            for other_sym, scr in _screen_many(provider, extra, workers).items():
                if scr is None or scr.market_cap is None:
                    continue
                other = _party(other_sym, scr, companies, usd(scr.market_cap, scr.currency))
                everyone[other_sym] = other
                if same_business(me, other) and holding_of(me, other) is me:
                    notes.append(f"{sym} (holding company of {other_sym}: both report the same revenue, so its "
                                 "business is its stake in that company and its enterprise value counts the "
                                 "rest at book value)")
                    rows = [x for x in rows if x["ticker"] != sym]
                    break


def build_target(ticker: str, universe: Universe, provider: DataProvider, usd: _UsdConverter) -> TargetProfile:
    row = universe.find(ticker)
    if row is None:
        raise PeerSelectionError(
            f"{ticker} is not in the equity universe (financedatabase); cannot classify it. "
            "Check the ticker or pick peers manually."
        )
    scr = provider.screen(ticker)
    if scr is None and row.name != ticker and not getattr(provider, "failure_reason", lambda _: None)(ticker):
        scr = provider.screen(row.name)
    if scr is None or scr.market_cap is None:
        # A provider that did not answer (rate limit, blocked address) is a different problem from a
        # company without market data, and the user can do something about only one of them (D-071).
        why = getattr(provider, "failure_reason", lambda _t: None)(ticker)
        if why:
            raise ProviderUnavailable(f"{ticker}: Yahoo Finance unavailable ({why}). Try again later.")
        if getattr(provider, "unknown", lambda _: False)(ticker):
            raise PeerSelectionError(f"{ticker}: ticker not found on Yahoo Finance (HTTP 404)")
        raise PeerSelectionError(f"{ticker}: no market data available to size the peer search")
    mcap_usd = usd(scr.market_cap, scr.currency)
    if mcap_usd is None:
        raise PeerSelectionError(f"{ticker}: no FX rate for {scr.currency}")
    return TargetProfile(
        ticker=ticker.strip().upper(), name=row["name"], country=row["country"], sector=row["sector"],
        industry_group=row["industry_group"], industry=row["industry"], company_key=row["company_key"],
        screening=scr, market_cap_usd=mcap_usd, symbol=str(row.name),
    )


CANDIDATE_COLUMNS = ["ticker", "name", "country", "sector", "industry_group", "industry", "match", "route",
                     "market_cap_usd", "size_x", "revenue_growth", "ebitda_margin", "description_similarity",
                     *[c for c, _, _ in SCORE_COMPONENTS], "score", "manual", "curated", "flags", "rationale"]


def select_peers(
    target: str,
    config: PeerConfig | None = None,
    include: list[str] | tuple[str, ...] = (),
    exclude: list[str] | tuple[str, ...] = (),
    universe: Universe | None = None,
    provider: DataProvider | None = None,
    fx_provider: FxProvider | None = None,
    as_of: date | None = None,
    curated: CuratedPeers | None = None,
    descriptions: DescriptionIndex | None = None,
    progress: Callable[[str], None] | None = None,
) -> PeerSelection:
    """Build the candidate pool, screen it, score it. `descriptions=None` -> classification + financials only.
    `progress` (optional) receives a short status line at each stage, for a loading indicator."""
    say = progress or (lambda _text: None)
    config = config or PeerConfig()
    universe = universe or load_universe()
    provider = provider or YFinanceProvider()
    as_of = as_of or date.today()
    usd = _UsdConverter(fx_provider or YFinanceFxProvider(), as_of)
    warnings: list[str] = []

    say(f"Reading the profile of {target}…")
    t = build_target(target, universe, provider, usd)
    lo_x, hi_x = config.size_band
    lo_usd, hi_usd = t.market_cap_usd * lo_x, t.market_cap_usd * hi_x
    # Absolute size floor (D-055): a relative band alone leaves mega caps without peers (0.1x of a
    # $3tn company is $300bn). With the default lower edge (or a looser one) the edge is therefore
    # never above size_floor_usd. A user who deliberately sets a tighter lower edge keeps it.
    floor_applied = lo_x <= DEFAULT_SIZE_BAND[0] and lo_usd > config.size_floor_usd
    if floor_applied:
        lo_usd = config.size_floor_usd
    band = (lo_usd / t.market_cap_usd, hi_x)          # applied band, as multiples of the target
    if t.screening.size_unreliable:
        warnings.append(f"{t.ticker}: {'; '.join(t.screening.flags)}. The size band is built on the "
                        "provider's market cap; check it")
    if descriptions is not None and not descriptions.has(t.symbol):
        warnings.append(f"{t.ticker} has no business description in the data source: peers are ranked on "
                        "classification and financials only")
        descriptions = None
    elif descriptions is None:
        warnings.append("Business-description similarity unavailable: peers are ranked on classification "
                        "and financials only")

    excluded_keys = {t.company_key}
    for x in exclude:
        row = universe.find(x)
        excluded_keys.add(row["company_key"] if row is not None else x.strip().upper())

    region_pool = filter_region(universe.companies, config.region, t.country)
    region_pool = region_pool[~region_pool["company_key"].isin(excluded_keys) & ~region_pool.index.isin(excluded_keys)]
    base = region_pool[region_pool["market_cap_category"].isin(size_buckets_for(lo_usd, hi_usd, config.bucket_slack))]

    say(f"Searching {len(base):,} companies in the size band and region…")
    pool = build_pool(t, base, descriptions, config)
    funnel = [
        {"step": "Universe", "count": len(universe.companies),
         "detail": "one primary listing per company (financedatabase)"},
        {"step": "Region and size pre-filter", "count": len(base),
         "detail": f"region {config.region}; size buckets around {band[0]:.2g}x–{band[1]:g}x the target"},
        {"step": "Candidate pool", "count": pool.counts.get("union", 0),
         "detail": ", ".join(f"{k} {v}" for k, v in pool.counts.items() if k != "union")},
    ]
    if pool.counts.get("union", 0) > config.max_screen:
        funnel.append({"step": "Screened (cap)", "count": len(pool.symbols),
                       "detail": f"best {config.max_screen} by description + classification pre-score"})

    screened = _screen_many(provider, pool.symbols, config.workers, progress)
    if not any(screened.values()):
        failure = getattr(provider, "failure_reason", lambda _: None)
        reason = next((failure(t) for t in screened if failure(t)), None)
        if reason:
            raise ProviderUnavailable(f"Yahoo Finance peer data unavailable ({reason})")
    say(f"Scoring {len(pool.symbols):,} candidates…")
    passing: dict[str, tuple[ScreeningData, float]] = {}
    unreliable: list[str] = []
    unreliable_cap: dict[str, float] = {}
    with_data = 0
    for sym in pool.symbols:
        scr = screened.get(sym)
        if scr is None or scr.market_cap is None:
            continue
        mcap_usd = usd(scr.market_cap, scr.currency)
        if mcap_usd is None:
            continue
        with_data += 1
        if lo_usd <= mcap_usd <= hi_usd:
            if scr.size_unreliable:          # we cannot say how big it is, so we cannot rank it on size
                unreliable.append(sym)
                unreliable_cap[sym] = mcap_usd
            else:
                passing[sym] = (scr, mcap_usd)
    funnel.append({"step": "With market data", "count": with_data, "detail": "market cap available"})

    n_screened_in_band = len(passing)
    in_band_caps = {s: m for s, (_, m) in passing.items()}
    target_name_key = _company_key(t.screening.name, t.country)
    passing, dupes = _dedupe_live(passing, universe.companies,
                                  target_name_key if target_name_key.split("|")[0] else None)

    # Ownership overlap (D-065): a peer must be an independent company. The target's own listed
    # subsidiaries, parents and holding companies are left out, and so is a holding company whose
    # business is another screened company (the operating company stays). Uses the market data
    # already downloaded (no extra calls).
    comp = universe.companies
    name_frequency = _name_frequency(universe)
    target_party = Party(t.ticker, t.screening.name or t.name, t.country, t.screening.insiders_held,
                         t.screening.parent_name, t.screening.revenue, t.screening.ebitda,
                         t.screening.financial_currency, t.market_cap_usd)
    passing, not_independent, parties = _ownership_check(passing, screened, target_party, comp, usd,
                                                         name_frequency)
    related: dict[str, str] = {}

    # Experiment (off by default): lower the edge from 0.1x only as far as needed to leave N candidates,
    # never below the absolute floor. Counted on distinct companies with a reliable market cap, using the
    # market data already downloaded (no extra calls). The list below the edge is dropped.
    edge_mode = "fixed"
    n_min = config.size_min_candidates
    if floor_applied and n_min > 0:
        lo_floor, lo_rel = lo_usd, t.market_cap_usd * lo_x
        caps = sorted((m for _, m in passing.values()), reverse=True)
        if len(caps) >= n_min and caps[n_min - 1] >= lo_rel:
            lo_usd, floor_applied = lo_rel, False        # 0.1x alone already leaves N: ordinary band
        elif len(caps) >= n_min:
            lo_usd, edge_mode = caps[n_min - 1], "adaptive"
        else:
            edge_mode = "limit"                          # fewer than N even at the floor: stay at the floor
        passing = {s: v for s, v in passing.items() if v[1] >= lo_usd}
        n_screened_in_band = sum(1 for m in in_band_caps.values() if m >= lo_usd)
        unreliable = [s for s in unreliable if unreliable_cap[s] >= lo_usd]
        band = (lo_usd / t.market_cap_usd, hi_x)
    n_edge = len(passing)

    band_text = f"{band[0]:.2g}x–{hi_x:g}x target market cap (${lo_usd / 1e9:,.1f}bn–${hi_usd / 1e9:,.1f}bn)"
    if floor_applied and edge_mode != "fixed":
        band_text += "; " + _floor_note(edge_mode, lo_x, t.market_cap_usd, lo_usd, config.size_floor_usd, n_min, n_edge)
    elif floor_applied:
        band_text += (f"; size floor applied: lower edge ${lo_usd / 1e9:,.0f}bn instead of "
                      f"${t.market_cap_usd * lo_x / 1e9:,.0f}bn ({lo_x:g}x), so the largest companies "
                      "still have a peer pool")
    funnel.append({"step": "In size band", "count": n_screened_in_band + len(unreliable), "detail": band_text})
    if unreliable:
        funnel.append({"step": "Market cap reliable", "count": n_screened_in_band,
                       "detail": "not scored (provider market cap does not reconcile with price x shares): "
                                 + ", ".join(unreliable)})
        warnings.append("Left out of the scoring because the market cap is not reliable: " + ", ".join(unreliable))

    if dupes:
        warnings.append("Removed duplicate listings of the same company: " + ", ".join(dupes))
        funnel.append({"step": "After duplicate removal", "count": len(passing) + len(not_independent),
                       "detail": ", ".join(dupes)})
    if len(passing) < config.min_peers:
        warnings.append(f"Only {len(passing)} candidates passed (wanted at least {config.min_peers}): "
                        "consider a wider size band or region")

    rows = []
    sim_of = (lambda sym: descriptions.similarity_to(t.symbol, [sym]).get(sym)) if descriptions else (lambda sym: None)

    def add_row(sym: str, scr: ScreeningData, mcap_usd: float, manual: bool, info: pd.Series | dict,
                is_curated: bool = False):
        # A peer the user asked for by hand (or a curated one) is kept even when it is tied to the
        # target by ownership, but it is flagged, and the comparability check will say so.
        flags = list(scr.flags)
        if manual or is_curated:
            link = ownership_link(_party(sym, scr, comp, mcap_usd), target_party, name_frequency)
            if link:
                related[sym] = link
                flags.append(f"not independent of the target: {link}")
        level = match_level(info, t)
        ratio = mcap_usd / t.market_cap_usd
        sim = pool.sims.get(sym, sim_of(sym))
        biz = business_closeness(sim, pool.sim_low, pool.sim_high)
        s = score_candidate(biz, level, ratio, scr.revenue_growth, scr.ebitda_margin,
                            t.screening.revenue_growth, t.screening.ebitda_margin, config, band)
        route = ", ".join(pool.routes.get(sym, []))
        prefix = f"curated ({curated.label}); " if is_curated else "manually added; " if manual else ""
        rows.append({
            "ticker": sym, "name": info.get("name") or scr.name, "country": info.get("country"),
            "sector": info.get("sector"), "industry_group": info.get("industry_group"),
            "industry": info.get("industry"),
            "match": "Curated" if is_curated else "Manually added" if manual else LEVEL_LABEL[level],
            "route": "curated" if is_curated else "manual" if manual else route,
            "market_cap_usd": mcap_usd, "size_x": ratio,
            "revenue_growth": scr.revenue_growth, "ebitda_margin": scr.ebitda_margin,
            "description_similarity": sim,
            **s, "manual": manual, "curated": is_curated, "flags": "; ".join(flags),
            "rationale": prefix + rationale(level, ratio, scr.revenue_growth, scr.ebitda_margin, t, info, biz,
                                            "" if (manual or is_curated) else route),
        })

    for sym, (scr, mcap_usd) in passing.items():
        add_row(sym, scr, mcap_usd, False, comp.loc[sym])
    rows, more = _drop_top_holdings(rows, config.top_n, parties, comp, provider, usd, config.workers)
    not_independent += more
    if not_independent:
        warnings.append("Left out because they are not independent companies: " + "; ".join(not_independent)
                        + ". Add one by hand if you disagree")
        funnel.append({"step": "After ownership check", "count": len(rows),
                       "detail": "; ".join(not_independent)})

    if curated is not None:
        for x in curated.peers:
            row = universe.find(x)
            sym = row.name if row is not None else x
            if sym == t.ticker or (row is not None and row.get("company_key") == t.company_key):
                continue
            # An explicit exclusion beats the curated list (by ticker or by company)
            if (sym in excluded_keys or x.strip().upper() in excluded_keys
                    or (row is not None and row.get("company_key") in excluded_keys)):
                warnings.append(f"Curated peer {x} left out because it was excluded")
                continue
            scr = provider.screen(sym)
            mcap_usd = usd(scr.market_cap, scr.currency) if scr else None
            if scr is None or mcap_usd is None:
                warnings.append(f"Curated peer {x}: no market data, left out")
                continue
            rows = [r for r in rows if r["ticker"] != sym]
            add_row(sym, scr, mcap_usd, False, row if row is not None else {"name": scr.name}, is_curated=True)
        warnings.insert(0, f"Using the curated peer set '{curated.label}' (peers_overrides.yaml), chosen by "
                           f"hand: {curated.rationale}")

    for x in include:
        row = universe.find(x)
        sym = row.name if row is not None else x.strip().upper()
        info = row if row is not None else {}
        # The target can never be its own peer (same ticker or same company, e.g. another listing of it)
        if sym in (t.ticker, t.symbol) or (row is not None and row.get("company_key") == t.company_key):
            warnings.append(f"Manual peer {x} is the target company itself, not added")
            continue
        scr = provider.screen(x) or (provider.screen(sym) if sym != x else None)
        mcap_usd = usd(scr.market_cap, scr.currency) if scr else None
        if scr is None or mcap_usd is None:
            warnings.append(f"Manual peer {x}: no market data, not added")
            continue
        rows = [r for r in rows if r["ticker"] != sym]
        add_row(sym, scr, mcap_usd, True, info)

    df = pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)
    if not df.empty:
        df["_dist"] = df["size_x"].map(lambda r: abs(math.log(r)))
        df = df.sort_values(["curated", "score", "_dist"], ascending=[False, False, True]).drop(columns="_dist")
    df["curated"] = df["curated"].astype(bool)
    df["manual"] = df["manual"].astype(bool)
    df = df.set_index("ticker")
    return PeerSelection(t, df, funnel, config, as_of, warnings, curated, descriptions is not None,
                         pool, frozenset(base.index), (lo_usd, hi_usd), floor_applied, tuple(unreliable),
                         edge_mode, n_edge, {s: w for s, w in related.items() if s in df.index})


# ============================================================================================
# Readable output
# ============================================================================================

def score_method_text(config: PeerConfig | None = None) -> str:
    """One-paragraph description of the score, shared by the app, CLI and Excel."""
    c = config or PeerConfig()
    w = c.weights
    return (f"Score (0–100) = business description {w.business:g} + classification {w.classification:g} "
            f"(same industry 100% / industry group 60% / sector 30%) + EBITDA margin {w.margin:g} "
            f"(0 at a {c.margin_tolerance:.0%} gap) + revenue growth {w.growth:g} (0 at a "
            f"{c.growth_tolerance:.0%} gap) + size {w.size:g} (log scale, 0 at the edge of the size "
            f"band). Missing data scores 0, so a peer is never rewarded for gaps.")


def format_selection(sel: PeerSelection, n: int | None = None) -> str:
    t, cfg = sel.target, sel.config
    w = 160
    out = ["=" * w,
           f"TARGET {t.name} ({t.ticker}) | {t.country} | {t.sector} > {t.industry_group} > {t.industry}",
           f"  market cap ${t.market_cap_usd / 1e9:,.1f}bn | revenue growth (last qtr YoY) "
           f"{_pct(t.screening.revenue_growth)} | EBITDA margin {_pct(t.screening.ebitda_margin)}"
           + (f" | (!) {'; '.join(t.screening.flags)}" if t.screening.flags else ""),
           f"  size band {sel.band_x[0]:.2g}x-{sel.band_x[1]:g}x | region {cfg.region} | as of {sel.as_of}"
           + (f" | {sel.size_floor_note}" if sel.size_floor_note else ""),
           "FUNNEL"]
    for f in sel.funnel:
        out.append(f"  {f['step']:<28}{f['count']:>7,}   {f['detail']}")
    out.append("-" * w)
    out.append(f"{'#':>2} {'Ticker':<12}{'Name':<30}{'Country':<15}{'Match':<16}{'Industry':<28}"
               f"{'MCap $bn':>9}{'Size':>6}{'Growth':>7}{'Margin':>7} |{'Biz':>5}{'Cls':>5}{'Mgn':>5}{'Grw':>5}"
               f"{'Size':>5}{'SCORE':>7}")
    for i, (sym, r) in enumerate(sel.top(n).iterrows(), 1):
        out.append(
            f"{i:>2} {sym:<12}{str(r['name'])[:29]:<30}{str(r['country'])[:14]:<15}{r['match']:<16}"
            f"{str(r['industry'])[:27]:<28}{r['market_cap_usd'] / 1e9:>9,.1f}{r['size_x']:>5.2f}x"
            f"{_pct(r['revenue_growth']):>7}{_pct(r['ebitda_margin']):>7} |{r['pts_business']:>5.1f}"
            f"{r['pts_class']:>5.1f}{r['pts_margin']:>5.1f}{r['pts_growth']:>5.1f}{r['pts_size']:>5.1f}"
            f"{r['score']:>7.1f}" + ("  [manually added]" if r["manual"] else "") + ("  (!)" if r["flags"] else "")
        )
    for sym, r in sel.top(n).iterrows():
        if r["flags"]:
            out.append(f"  (!) {sym}: {r['flags']}")
    shown = len(sel.top(n))
    if sel.curated is not None:
        out.append(f"  (curated set '{sel.curated.label}': {shown} peers; {len(sel.candidates) - shown} automatic "
                   f"candidates available with --peer-set auto or --include)")
    else:
        out.append(f"  ({len(sel.candidates)} candidates passed all filters; showing top {shown})")
    out.append("  " + score_method_text(cfg))
    for x in sel.warnings:
        out.append(f"  ! {x}")
    out.append("=" * w)
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    from comps.peers.embeddings import load_descriptions

    p = argparse.ArgumentParser(description="Find and rank comparable companies.")
    p.add_argument("tickers", nargs="+")
    p.add_argument("--top", type=int, default=15)
    p.add_argument("--region", default="Global", choices=REGION_CHOICES)
    p.add_argument("--band", type=float, nargs=2, default=PeerConfig().size_band, metavar=("LOW", "HIGH"))
    p.add_argument("--min-peers", type=int, default=10)
    p.add_argument("--include", nargs="*", default=[])
    p.add_argument("--exclude", nargs="*", default=[])
    args = p.parse_args(argv)

    cfg = PeerConfig(size_band=tuple(args.band), region=args.region, min_peers=args.min_peers, top_n=args.top)
    universe = load_universe()
    descriptions = load_descriptions()
    for tk in args.tickers:
        try:
            sel = select_peers(tk, cfg, include=args.include, exclude=args.exclude, universe=universe,
                               descriptions=descriptions)
        except PeerSelectionError as exc:
            print(f"ERROR {exc}")
            continue
        print(format_selection(sel, args.top))


if __name__ == "__main__":
    main()
