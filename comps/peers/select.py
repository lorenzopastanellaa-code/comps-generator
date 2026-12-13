"""Score and rank peer candidates for a target company.

Funnel (each step is recorded so the user can see why the list looks the way it does):

  1. Universe: one primary listing per company (peers/universe.py); the target itself removed.
  2. Region filter (Global / Europe / North America / Asia / Same country).
  3. Classification tier: same INDUSTRY first. If fewer than ``min_peers`` survive the size band,
     widen to the same INDUSTRY GROUP, then the same SECTOR.
  4. Cheap size pre-filter on financedatabase size buckets, then live screening data
     (market cap, revenue growth, EBITDA margin) from the data provider.
  5. Exact size band on live market cap in USD (default 0.25x-4x the target).
  6. Similarity score (0-100), shown component by component:
        industry match  40 (same industry) / 25 (same industry group) / 10 (same sector)
        size proximity  20 x (1 - |ln(size ratio)| / ln(band edge))
        revenue growth  20 x (1 - |growth gap| / 20pp)
        EBITDA margin   20 x (1 - |margin gap| / 20pp)
     A missing metric scores 0 for that component (we don't reward what we can't verify).
  7. Manual overrides: ``include`` adds peers regardless of filters, ``exclude`` removes them.

Run ``python -m comps.peers.select RACE.MI --top 15`` to print the ranking.
"""

from __future__ import annotations

import argparse
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from comps.data.fetch import DataProvider, YFinanceProvider
from comps.data.fx import FxError, FxProvider, YFinanceFxProvider, get_fx_rate
from comps.data.models import ScreeningData
from comps.reference import CuratedPeers
from comps.peers.universe import (
    SUFFIX_RANK,
    MARKET_CAP_ORDER,
    MARKET_CAP_BUCKETS_USD,
    REGION_CHOICES,
    Universe,
    filter_classification,
    filter_region,
    load_universe,
    normalize_name,
    size_buckets_for,
    suffix_of,
)

LEVELS = ("industry", "industry_group", "sector")
LEVEL_LABEL = {"industry": "Industry", "industry_group": "Industry group", "sector": "Sector", None: "None"}


class PeerSelectionError(Exception):
    pass


@dataclass(frozen=True)
class ScoreWeights:
    industry: float = 40.0        # same industry
    industry_group: float = 25.0  # same industry group only
    sector: float = 10.0          # same sector only
    size: float = 20.0
    growth: float = 20.0
    margin: float = 20.0


@dataclass(frozen=True)
class PeerConfig:
    size_band: tuple[float, float] = (0.25, 4.0)   # peer market cap / target market cap
    region: str = "Global"
    min_peers: int = 10                            # widen classification until this many pass
    top_n: int = 15
    growth_tolerance: float = 0.20                 # 20pp gap -> 0 growth points
    margin_tolerance: float = 0.20                 # 20pp gap -> 0 margin points
    max_screen_per_tier: int = 400                 # cap on provider calls per tier
    bucket_slack: float = 2.0                      # pre-filter tolerance on stale size buckets
    workers: int = 6
    weights: ScoreWeights = field(default_factory=ScoreWeights)

    def __post_init__(self):
        lo, hi = self.size_band
        if not 0 < lo < 1 < hi:
            raise ValueError("size_band must be (lower < 1 < upper), e.g. (0.25, 4.0)")
        if self.region not in REGION_CHOICES:
            raise ValueError(f"region must be one of {REGION_CHOICES}")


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


@dataclass
class PeerSelection:
    target: TargetProfile
    candidates: pd.DataFrame          # every candidate that passed, scored, best first
    funnel: list[dict]                # per classification tier: counts at each filter
    levels_used: list[str]
    config: PeerConfig
    as_of: date
    warnings: list[str] = field(default_factory=list)
    curated: CuratedPeers | None = None   # set when the curated peer set is in use (D-045)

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
    for level in LEVELS:
        if candidate.get(level) is not None and candidate.get(level) == getattr(target, level):
            return level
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
    if a is None or b is None:
        return None
    return max(0.0, 1.0 - abs(a - b) / tolerance)


def score_candidate(
    level: str | None,
    size_ratio: float,
    growth: float | None,
    margin: float | None,
    target_growth: float | None,
    target_margin: float | None,
    config: PeerConfig,
) -> dict[str, float]:
    w = config.weights
    industry_pts = {"industry": w.industry, "industry_group": w.industry_group, "sector": w.sector}.get(level, 0.0)
    size_pts = w.size * size_closeness(size_ratio, config.size_band)
    g = gap_closeness(growth, target_growth, config.growth_tolerance)
    m = gap_closeness(margin, target_margin, config.margin_tolerance)
    growth_pts = 0.0 if g is None else w.growth * g
    margin_pts = 0.0 if m is None else w.margin * m
    return {
        "pts_industry": industry_pts,
        "pts_size": size_pts,
        "pts_growth": growth_pts,
        "pts_margin": margin_pts,
        "score": industry_pts + size_pts + growth_pts + margin_pts,
    }


def _pct(v: float | None) -> str:
    return "n/a" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.0%}"


def rationale(level, ratio, growth, margin, target: TargetProfile, cand: pd.Series | dict) -> str:
    what = {
        "industry": f"same industry ({target.industry})",
        "industry_group": f"same industry group ({target.industry_group}), industry {cand.get('industry')}",
        "sector": f"same sector ({target.sector}), industry {cand.get('industry')}",
        None: f"different sector ({cand.get('sector')})",
    }[level]
    tg, tm = target.screening.revenue_growth, target.screening.ebitda_margin
    return (f"{what}; {ratio:.2f}x target size; growth {_pct(growth)} vs {_pct(tg)}; "
            f"EBITDA margin {_pct(margin)} vs {_pct(tm)}")


# ============================================================================================
# Selection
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
            except FxError:
                self.rates[ccy] = None
        rate = self.rates[ccy]
        return None if rate is None else amount * rate


def _bucket_of(mcap_usd: float) -> str:
    for b, (lo, hi) in MARKET_CAP_BUCKETS_USD.items():
        if lo <= mcap_usd < hi:
            return b
    return "Mega Cap"


def _screen_many(provider: DataProvider, tickers: list[str], workers: int) -> dict[str, ScreeningData | None]:
    def one(t):
        try:
            return t, provider.screen(t)
        except Exception:
            return t, None

    if not tickers:
        return {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return dict(pool.map(one, tickers))


def _dedupe_live(passing: dict, companies: pd.DataFrame) -> tuple[dict, list[str]]:
    """Second dedup pass on the provider's CURRENT company name.

    financedatabase can keep a stale ticker under an old name (DAI.F 'Daimler AG' is today's
    Mercedes-Benz Group, also present as MBG.DE). The live name exposes the duplicate.
    Keeps the listing with the best venue rank (.DE over .F), then the shorter ticker.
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
    return keep, dropped


def build_target(ticker: str, universe: Universe, provider: DataProvider, usd: _UsdConverter) -> TargetProfile:
    row = universe.find(ticker)
    if row is None:
        raise PeerSelectionError(
            f"{ticker} is not in the equity universe (financedatabase); cannot classify it. "
            "Check the ticker or pick peers manually."
        )
    scr = provider.screen(ticker) or provider.screen(row.name)
    if scr is None or scr.market_cap is None:
        raise PeerSelectionError(f"{ticker}: no market data available to size the peer search")
    mcap_usd = usd(scr.market_cap, scr.currency)
    if mcap_usd is None:
        raise PeerSelectionError(f"{ticker}: no FX rate for {scr.currency}")
    return TargetProfile(
        ticker=ticker.strip().upper(), name=row["name"], country=row["country"], sector=row["sector"],
        industry_group=row["industry_group"], industry=row["industry"], company_key=row["company_key"],
        screening=scr, market_cap_usd=mcap_usd,
    )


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
) -> PeerSelection:
    """Screen and score peers. With `curated`, the curated tickers are added, marked and ranked first.

    The automatic screen still runs, so its candidates stay available as optional extras.
    """
    config = config or PeerConfig()
    universe = universe or load_universe()
    provider = provider or YFinanceProvider()
    as_of = as_of or date.today()
    usd = _UsdConverter(fx_provider or YFinanceFxProvider(), as_of)
    warnings: list[str] = []

    t = build_target(target, universe, provider, usd)
    lo_x, hi_x = config.size_band
    lo_usd, hi_usd = t.market_cap_usd * lo_x, t.market_cap_usd * hi_x

    excluded_keys = {t.company_key}
    for x in exclude:
        row = universe.find(x)
        excluded_keys.add(row["company_key"] if row is not None else x.strip().upper())

    pool = filter_region(universe.companies, config.region, t.country)
    pool = pool[~pool["company_key"].isin(excluded_keys) & ~pool.index.isin(excluded_keys)]
    buckets = size_buckets_for(lo_usd, hi_usd, config.bucket_slack)
    target_bucket = MARKET_CAP_ORDER.index(_bucket_of(t.market_cap_usd))

    screened: dict[str, ScreeningData | None] = {}
    passing: dict[str, tuple[ScreeningData, float]] = {}
    funnel, levels_used = [], []

    for level in LEVELS:
        tier = filter_classification(pool, level, getattr(t, level))
        tier_b = tier[tier["market_cap_category"].isin(buckets)]
        order = tier_b["market_cap_category"].map(lambda b: abs(MARKET_CAP_ORDER.index(b) - target_bucket))
        to_screen = [s for s in order.sort_values(kind="stable").index if s not in screened]
        if len(to_screen) > config.max_screen_per_tier:
            warnings.append(f"{LEVEL_LABEL[level]} tier: screened only {config.max_screen_per_tier} "
                            f"of {len(to_screen)} candidates (closest size buckets first)")
            to_screen = to_screen[: config.max_screen_per_tier]
        screened.update(_screen_many(provider, to_screen, config.workers))

        with_data = 0
        for sym in tier_b.index:
            scr = screened.get(sym)
            if scr is None or scr.market_cap is None:
                continue
            mcap_usd = usd(scr.market_cap, scr.currency)
            if mcap_usd is None:
                continue
            with_data += 1
            if lo_usd <= mcap_usd <= hi_usd:
                passing[sym] = (scr, mcap_usd)
        levels_used.append(level)
        funnel.append({
            "tier": LEVEL_LABEL[level], "value": getattr(t, level),
            "in_classification": len(tier), "in_size_buckets": len(tier_b),
            "with_market_data": with_data, "cumulative_in_size_band": len(passing),
        })
        if len(passing) >= config.min_peers:
            break

    passing, dupes = _dedupe_live(passing, universe.companies)
    if dupes:
        warnings.append("Removed duplicate listings of the same company: " + ", ".join(dupes))

    if levels_used[-1] != "industry" and len(passing) >= config.min_peers:
        n_industry = funnel[0]["cumulative_in_size_band"]
        warnings.append(f"Search widened to {LEVEL_LABEL[levels_used[-1]].lower()} level: just {n_industry} "
                        f"same-industry companies fall within the size band. Widen the size band, or ask for "
                        f"fewer peers, to stay within {t.industry}.")
    if len(passing) < config.min_peers:
        warnings.append(f"Only {len(passing)} peers found even at sector level "
                        f"(minimum {config.min_peers}): consider a wider size band or region")

    rows = []
    comp = universe.companies

    def add_row(sym: str, scr: ScreeningData, mcap_usd: float, manual: bool, info: pd.Series | dict,
                is_curated: bool = False):
        level = match_level(info, t)
        ratio = mcap_usd / t.market_cap_usd
        s = score_candidate(level, ratio, scr.revenue_growth, scr.ebitda_margin,
                            t.screening.revenue_growth, t.screening.ebitda_margin, config)
        rows.append({
            "ticker": sym, "name": info.get("name") or scr.name, "country": info.get("country"),
            "sector": info.get("sector"), "industry_group": info.get("industry_group"),
            "industry": info.get("industry"),
            "match": ("Curated" if is_curated else "Manual" if manual and level is None else LEVEL_LABEL[level]),
            "market_cap_usd": mcap_usd, "size_x": ratio,
            "revenue_growth": scr.revenue_growth, "ebitda_margin": scr.ebitda_margin,
            **s, "manual": manual, "curated": is_curated, "flags": "; ".join(scr.flags),
            "rationale": (f"curated ({curated.label}); " if is_curated else "manually added; " if manual else "")
            + rationale(level, ratio, scr.revenue_growth, scr.ebitda_margin, t, info),
        })

    for sym, (scr, mcap_usd) in passing.items():
        add_row(sym, scr, mcap_usd, False, comp.loc[sym])

    if curated is not None:
        for x in curated.peers:
            row = universe.find(x)
            sym = row.name if row is not None else x
            if sym == t.ticker or (row is not None and row.get("company_key") == t.company_key):
                continue
            scr = provider.screen(sym)
            mcap_usd = usd(scr.market_cap, scr.currency) if scr else None
            if scr is None or mcap_usd is None:
                warnings.append(f"Curated peer {x}: no market data, left out")
                continue
            rows = [r for r in rows if r["ticker"] != sym]
            add_row(sym, scr, mcap_usd, False, row if row is not None else {"name": scr.name}, is_curated=True)
        warnings.insert(0, f"Using the curated peer set '{curated.label}' (peers_overrides.yaml): "
                           f"{curated.rationale}")

    for x in include:
        row = universe.find(x)
        sym = row.name if row is not None else x.strip().upper()
        info = row if row is not None else {}
        scr = provider.screen(x) or (provider.screen(sym) if sym != x else None)
        mcap_usd = usd(scr.market_cap, scr.currency) if scr else None
        if scr is None or mcap_usd is None:
            warnings.append(f"Manual peer {x}: no market data, not added")
            continue
        rows = [r for r in rows if r["ticker"] != sym]
        add_row(sym, scr, mcap_usd, True, info)

    cols = ["ticker", "name", "country", "sector", "industry_group", "industry", "match", "market_cap_usd",
            "size_x", "revenue_growth", "ebitda_margin", "pts_industry", "pts_size", "pts_growth",
            "pts_margin", "score", "manual", "curated", "flags", "rationale"]
    df = pd.DataFrame(rows, columns=cols)
    if not df.empty:
        df["_dist"] = df["size_x"].map(lambda r: abs(math.log(r)))
        df = df.sort_values(["curated", "score", "_dist"], ascending=[False, False, True]).drop(columns="_dist")
    df["curated"] = df["curated"].astype(bool)
    df = df.set_index("ticker")
    return PeerSelection(t, df, funnel, levels_used, config, as_of, warnings, curated)


# ============================================================================================
# Readable output
# ============================================================================================

def format_selection(sel: PeerSelection, n: int | None = None) -> str:
    t, cfg = sel.target, sel.config
    w = 150
    out = ["=" * w,
           f"TARGET {t.name} ({t.ticker}) | {t.country} | {t.sector} > {t.industry_group} > {t.industry}",
           f"  market cap ${t.market_cap_usd / 1e9:,.1f}bn | revenue growth (last qtr YoY) "
           f"{_pct(t.screening.revenue_growth)} | EBITDA margin {_pct(t.screening.ebitda_margin)}"
           + (f" | (!) {'; '.join(t.screening.flags)}" if t.screening.flags else ""),
           f"  size band {cfg.size_band[0]}x-{cfg.size_band[1]}x = ${t.market_cap_usd * cfg.size_band[0] / 1e9:,.1f}bn"
           f" to ${t.market_cap_usd * cfg.size_band[1] / 1e9:,.1f}bn | region {cfg.region} | "
           f"min peers {cfg.min_peers} | as of {sel.as_of}",
           "FUNNEL"]
    for f in sel.funnel:
        out.append(f"  {f['tier']:<15} {f['value']:<36} in class {f['in_classification']:>5} -> size buckets "
                   f"{f['in_size_buckets']:>4} -> with data {f['with_market_data']:>4} -> "
                   f"in band (cumulative) {f['cumulative_in_size_band']:>3}")
    out.append("-" * w)
    out.append(f"{'#':>2} {'Ticker':<14}{'Name':<30}{'Country':<15}{'Match':<15}{'Industry':<28}"
               f"{'MCap $bn':>9}{'Size':>6}{'Growth':>7}{'Margin':>7} |{'Ind':>4}{'Size':>5}{'Grw':>5}{'Mgn':>5}"
               f"{'SCORE':>7}")
    for i, (sym, r) in enumerate(sel.top(n).iterrows(), 1):
        out.append(
            f"{i:>2} {sym:<14}{str(r['name'])[:29]:<30}{str(r['country'])[:14]:<15}{r['match']:<15}"
            f"{str(r['industry'])[:27]:<28}{r['market_cap_usd'] / 1e9:>9,.1f}{r['size_x']:>5.2f}x"
            f"{_pct(r['revenue_growth']):>7}{_pct(r['ebitda_margin']):>7} |{r['pts_industry']:>4.0f}"
            f"{r['pts_size']:>5.1f}{r['pts_growth']:>5.1f}{r['pts_margin']:>5.1f}{r['score']:>7.1f}"
            + ("  [manual]" if r["manual"] else "") + ("  (!)" if r["flags"] else "")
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
    for x in sel.warnings:
        out.append(f"  ! {x}")
    out.append("=" * w)
    return "\n".join(out)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Find and rank comparable companies.")
    p.add_argument("tickers", nargs="+")
    p.add_argument("--top", type=int, default=15)
    p.add_argument("--region", default="Global", choices=REGION_CHOICES)
    p.add_argument("--band", type=float, nargs=2, default=(0.25, 4.0), metavar=("LOW", "HIGH"))
    p.add_argument("--min-peers", type=int, default=10)
    p.add_argument("--include", nargs="*", default=[])
    p.add_argument("--exclude", nargs="*", default=[])
    args = p.parse_args(argv)

    cfg = PeerConfig(size_band=tuple(args.band), region=args.region, min_peers=args.min_peers, top_n=args.top)
    universe = load_universe()
    for tk in args.tickers:
        try:
            sel = select_peers(tk, cfg, include=args.include, exclude=args.exclude, universe=universe)
        except PeerSelectionError as exc:
            print(f"ERROR {exc}")
            continue
        print(format_selection(sel, args.top))


if __name__ == "__main__":
    main()
