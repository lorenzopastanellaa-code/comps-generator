"""Peer-selection benchmark: how close is the automatic peer set to the peers companies name themselves?

Reference sets (benchmark/reference_peers.yaml) come from the companies' own documents: proxy-statement
compensation peer groups, remuneration-report TSR peer groups, annual-report competition sections.
Each entry cites its document, URL and a verbatim excerpt. They are an imperfect yardstick (pay peer
groups also reflect the talent market, and they mix sizes), but they are objective and public, which a
reference set written from memory is not.

Two families of metrics, per target:

  1. Overlap with the reference set (does the algorithm find the companies the company itself names?)
       precision@10 = reference peers among the top 10 / number of peers returned (max 10)
       recall@10    = reference peers among the top 10 / reference peers that exist in our universe
     Companies are matched on the universe's company key, so GOOG vs GOOGL or RIO.L vs RIO.AX count as
     the same company. Reference peers that are private, delisted or missing from the universe are
     reported but do not count against recall: no selection method could return them.

  2. Valuation fit (do the peers trade like the target?)
       log ratio = ln(target multiple / peer median multiple)
     0 means the target trades exactly at the peer median; +0.69 means 2x the median; -0.69 half.
     Log because ratios are multiplicative: 2x above and 2x below are equally bad fits. Computed for
     EV/EBITDA LTM and EV/Revenue LTM (and P/E NTM, the only meaningful one for banks), for the
     algorithm's peers AND for the reference peers, so the two can be compared.

For every reference peer the algorithm missed, `miss_reason` says which step of the funnel lost it.
That is the diagnosis: it tells us whether the classification gate, the size band or the score is to blame.

Run:  python -m comps.peers.benchmark --out benchmark/results/step1_baseline
"""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

from comps.data.models import ScreeningData
from comps.peers.universe import Universe

ROOT = Path(__file__).resolve().parents[2]
REFERENCE_PATH = ROOT / "benchmark" / "reference_peers.yaml"
FIT_KEYS = ("ev_ebitda_ltm", "ev_revenue_ltm", "pe_ntm")
K = 10

# Funnel steps a reference peer can be lost at, in funnel order (see miss_reason).
REASONS = (
    "selected",
    "not listed",            # private / delisted / acquired: no method could return it
    "not in universe",       # listed, but missing from financedatabase
    "different sector",      # the classification gate never reaches it, at any tier
    "tier not reached",      # same sector, but the funnel stopped at a narrower tier
    "no market data",        # in the tier, but the data provider returned nothing usable
    "outside size band",     # in the tier, but market cap outside 0.25x-4x
    "ranked below top 10",   # passed every filter, lost on the score
    "other filter",          # in the tier and band, but dropped (size-bucket pre-filter, dedup, cap on screens)
)

LEVEL_ORDER = ("industry", "industry_group", "sector")


# ============================================================================================
# Pure metrics
# ============================================================================================

def overlap(selected_keys: list[str], reference_keys: set[str], k: int = K) -> dict:
    """Hits, precision@k and recall@k between a ranked peer list and a reference set (company keys).

    Precision is divided by the number of peers actually returned (at most k), not by k: a mega-cap
    with only 5 companies in its size band is judged on the 5 it could return.
    Recall is divided by the reference peers that exist in the universe (the caller passes only those).
    With no reachable reference peer, both are undefined (None), not zero: there is nothing to find.
    """
    top = list(dict.fromkeys(selected_keys))[:k]
    hits = [x for x in top if x in reference_keys]
    return {
        "hits": len(hits),
        "returned": len(top),
        "reachable_ref": len(reference_keys),
        "precision": len(hits) / len(top) if top and reference_keys else None,
        "recall": len(hits) / len(reference_keys) if reference_keys else None,
    }


def log_ratio(target_multiple: float | None, peer_median: float | None) -> float | None:
    """ln(target / peer median). None when either side is missing or not positive (NM)."""
    if target_multiple is None or peer_median is None:
        return None
    if not (target_multiple > 0 and peer_median > 0):
        return None
    if any(isinstance(v, float) and math.isnan(v) for v in (target_multiple, peer_median)):
        return None
    return math.log(target_multiple / peer_median)


def coarsest_match(ref_row: dict, target: dict) -> str | None:
    """Narrowest classification level the reference peer shares with the target (None = other sector)."""
    for level in LEVEL_ORDER:
        if ref_row.get(level) is not None and ref_row.get(level) == target.get(level):
            return level
    return None


def miss_reason(*, listed: bool, in_universe: bool, selected: bool, in_candidates: bool,
                match: str | None, last_level: str, has_data: bool | None, in_band: bool | None) -> str:
    """Which funnel step lost a reference peer (first failing step wins, in funnel order)."""
    if selected:
        return "selected"
    if not listed:
        return "not listed"
    if not in_universe:
        return "not in universe"
    if in_candidates:
        return "ranked below top 10"
    if match is None:
        return "different sector"
    if LEVEL_ORDER.index(match) > LEVEL_ORDER.index(last_level):
        return "tier not reached"
    if has_data is False:
        return "no market data"
    if in_band is False:
        return "outside size band"
    return "other filter"


# Two-stage selection (Step 2 onwards, D-051): the steps a reference peer can be lost at, in order.
POOL_REASONS = (
    "selected",
    "not listed",
    "not in universe",
    "ranked below top 10",   # screened, in band, scored lower than 10 others
    "size pre-filter",       # region filter or size bucket far outside the relaxed band
    "outside sector scope",  # neither the target's sector nor an adjacent one, and not same industry
    "not in pool",           # in scope, but not close enough on description/classification to be pooled
    "pool cap",              # pooled, but beyond the cap on market-data calls
    "no market data",
    "outside size band",     # live market cap outside the relaxed band
    "other filter",          # duplicate listing removed, etc.
)


def pool_miss_reason(*, listed: bool, in_universe: bool, selected: bool, in_candidates: bool,
                     prefiltered: bool, in_scope: bool, pooled: bool, screened: bool,
                     has_data: bool | None, in_band: bool | None) -> str:
    """Which step of the two-stage selection lost a reference peer (first failing step wins)."""
    if selected:
        return "selected"
    if not listed:
        return "not listed"
    if not in_universe:
        return "not in universe"
    if in_candidates:
        return "ranked below top 10"
    if not prefiltered:
        return "size pre-filter"
    if not pooled:
        return "not in pool" if in_scope else "outside sector scope"
    if not screened:
        return "pool cap"
    if has_data is False:
        return "no market data"
    if in_band is False:
        return "outside size band"
    return "other filter"


def summarize(rows: list[dict]) -> dict:
    """Benchmark-level summary: mean overlap, median |log ratio|, how often the fit is off by > 2x."""
    df = pd.DataFrame(rows)
    out = {"tickers": len(df)}

    def col(name: str) -> pd.Series:
        return pd.to_numeric(df[name], errors="coerce").dropna() if name in df else pd.Series(dtype=float)

    for name in ("precision", "recall"):
        s = col(name)
        out[f"mean_{name}"] = float(s.mean()) if len(s) else None
    for side in ("algo", "ref"):
        for key in FIT_KEYS:
            s = col(f"{side}_lr_{key}").abs()
            out[f"{side}_median_abs_lr_{key}"] = float(s.median()) if len(s) else None
            out[f"{side}_share_off_2x_{key}"] = float((s > math.log(2)).mean()) if len(s) else None
            out[f"{side}_n_{key}"] = int(len(s))
    return out


def summarize_groups(rows: list[dict]) -> dict:
    """Summary for all tickers and per group: reference type (industry / pay) and split (tune / holdout).

    Overlap only means something where a reference set exists, so 'none' tickers enter the valuation-fit
    numbers only (their precision / recall are None and are skipped by summarize()).
    """
    groups = {"all": rows}
    for key in ("ref_type", "split"):
        for value in sorted({r.get(key) for r in rows if r.get(key)}):
            groups[f"{key}={value}"] = [r for r in rows if r.get(key) == value]
    return {name: summarize(rs) for name, rs in groups.items()}


# ============================================================================================
# Reference file
# ============================================================================================

@dataclass
class RefPeer:
    name: str
    ticker: str | None
    listed: bool = True


@dataclass
class RefEntry:
    ticker: str
    case: str
    source_type: str
    document: str
    url: str
    excerpt: str
    peers: list[RefPeer] = field(default_factory=list)
    split: str = "tune"           # tune | holdout (used from Step 2 on)
    notes: str = ""
    ref_type: str = "pay"         # industry | pay | none (see benchmark/reference_peers.yaml header)
    verified: bool = True         # excerpt checked against the full document text


def load_reference(path: Path = REFERENCE_PATH) -> list[RefEntry]:
    data = yaml.safe_load(path.read_text())
    out = []
    for ticker, e in data["companies"].items():
        peers = [RefPeer(p["name"], p.get("ticker"), bool(p.get("listed", True))) for p in e["peers"]]
        out.append(RefEntry(ticker, e.get("case", ""), e["source_type"], e["document"], e["url"],
                            e["excerpt"], peers, e.get("split", "tune"), e.get("notes", ""),
                            e.get("ref_type", "pay"), bool(e.get("verified", True))))
    return out


# ============================================================================================
# Runner (network)
# ============================================================================================

def _key(universe: Universe, ticker: str | None) -> tuple[str | None, dict | None]:
    if not ticker:
        return None, None
    row = universe.find(ticker)
    if row is None:
        return None, None
    return row["company_key"], {"symbol": row.name, **row.to_dict()}


def _fit(run, keys=FIT_KEYS) -> dict:
    res = run.result
    out = {}
    for k in keys:
        tm = res.target.multiples[k]
        st = res.stats[k]
        out[f"target_{k}"] = None if tm.is_nm else tm.value
        out[f"median_{k}"] = st.median
        out[f"n_{k}"] = st.n
        out[f"lr_{k}"] = log_ratio(None if tm.is_nm else tm.value, st.median)
    return out


def run_one(entry: RefEntry, universe: Universe, provider, fx_provider, n_peers: int = K,
            descriptions=None, config=None) -> dict:
    from comps.pipeline import build_from_tickers
    from comps.peers.select import ADJACENT_SECTORS, PeerConfig, select_peers

    config = config or PeerConfig(top_n=n_peers, min_peers=n_peers)
    t0 = time.perf_counter()
    sel = select_peers(entry.ticker, config, universe=universe, provider=provider,
                       fx_provider=fx_provider, curated=None, descriptions=descriptions)
    screen_seconds = time.perf_counter() - t0
    top = list(sel.top(n_peers).index)
    comp = universe.companies
    top_keys = [comp.at[s, "company_key"] if s in comp.index else s for s in top]
    cand_keys = {comp.at[s, "company_key"] if s in comp.index else s for s in sel.candidates.index}
    t = sel.target
    tgt = {"industry": t.industry, "industry_group": t.industry_group, "sector": t.sector}
    scope_sectors = {t.sector, *ADJACENT_SECTORS.get(t.sector, ())}
    pooled = set(sel.pool.routes) if sel.pool else set()
    screened = set(sel.pool.symbols) if sel.pool else set()
    lo, hi = sel.band_x            # the band actually applied (size floor included, D-055)

    ref_rows, reachable, ref_tickers = [], set(), []
    for p in entry.peers:
        key, row = _key(universe, p.ticker) if p.listed else (None, None)
        if key == t.company_key:
            continue
        sym = None
        if row is not None:
            hit = comp.index[comp["company_key"] == key]
            sym = hit[0] if len(hit) else None
        scr: ScreeningData | None = provider.screen(p.ticker) if (p.listed and p.ticker) else None
        ratio = None
        if scr is not None and scr.market_cap:
            from comps.data.fx import FxError, get_fx_rate
            try:
                usd = scr.market_cap * get_fx_rate(scr.currency, "USD", sel.as_of, fx_provider).rate
                ratio = usd / t.market_cap_usd
            except FxError:
                pass
        match = coarsest_match(row, tgt) if row else None
        in_scope = bool(row) and (row.get("sector") in scope_sectors or row.get("industry") == t.industry)
        reason = pool_miss_reason(
            listed=p.listed and bool(p.ticker), in_universe=key is not None, selected=key in top_keys,
            in_candidates=key in cand_keys, prefiltered=sym in sel.prefiltered, in_scope=in_scope,
            pooled=sym in pooled, screened=sym in screened, has_data=scr is not None,
            in_band=None if ratio is None else lo <= ratio <= hi)
        if key is not None:
            reachable.add(key)
        if p.listed and p.ticker and scr is not None:
            ref_tickers.append(p.ticker)
        cand = sel.candidates.loc[sym] if sym in sel.candidates.index else None
        ref_rows.append({"name": p.name, "ticker": p.ticker, "listed": p.listed,
                         "industry": row.get("industry") if row else None, "match": match,
                         "size_x": ratio, "in_band": None if ratio is None else lo <= ratio <= hi,
                         "ebitda_margin": scr.ebitda_margin if scr else None, "reason": reason,
                         "route": sel.pool.routes.get(sym) if sel.pool and sym else None,
                         "score": None if cand is None else float(cand["score"])})

    ov = overlap(top_keys, reachable)
    out = {
        "ticker": entry.ticker, "case": entry.case, "split": entry.split, "ref_type": entry.ref_type,
        "name": t.name, "industry": t.industry, "sector": t.sector,
        "tier": "pool " + ", ".join(f"{k} {v}" for k, v in (sel.pool.counts.items() if sel.pool else [])),
        "uses_descriptions": sel.uses_descriptions,
        "target_margin": t.screening.ebitda_margin,
        "algo_peers": top, "ref_listed": len([p for p in entry.peers if p.listed]),
        **ov, "screen_seconds": round(screen_seconds, 1), "ref_detail": ref_rows,
        "algo_peer_margin_median": (pd.to_numeric(sel.top(n_peers)["ebitda_margin"], errors="coerce").median()),
    }
    for side, tickers in (("algo", top), ("ref", ref_tickers)):
        try:
            fit = _fit(build_from_tickers(entry.ticker, tickers, "USD", provider=provider, fx_provider=fx_provider))
        except Exception as exc:          # one bad company must not stop the benchmark
            fit = {"error": str(exc)[:200]}
        out.update({f"{side}_{k}": v for k, v in fit.items()})
    return out


def run_benchmark(entries: list[RefEntry], out_dir: Path, merge: bool = False) -> list[dict]:
    """Run every entry; with merge=True, re-run only these entries and keep the other saved rows."""
    from comps.data.fetch import YFinanceProvider
    from comps.data.fx import YFinanceFxProvider
    from comps.peers.universe import load_universe

    from comps.peers.embeddings import load_descriptions

    universe, provider, fx = load_universe(), YFinanceProvider(), YFinanceFxProvider()
    descriptions = load_descriptions()
    rows = []
    for e in entries:
        try:
            r = run_one(e, universe, provider, fx, descriptions=descriptions)
        except Exception as exc:
            r = {"ticker": e.ticker, "case": e.case, "split": e.split, "ref_type": e.ref_type, "error": str(exc)[:300]}
        rows.append(r)
        print(f"{e.ticker:<11} P@10={r.get('precision')} R@10={r.get('recall')} "
              f"lrEBITDA={r.get('algo_lr_ev_ebitda_ltm')} t={r.get('screen_seconds')}s {r.get('error', '')}",
              flush=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    if merge and (out_dir / "results.json").exists():
        new = {r["ticker"]: r for r in rows}
        old = json.loads((out_dir / "results.json").read_text())
        order = [e.ticker for e in load_reference()]
        merged = {r["ticker"]: r for r in old} | new
        rows = [merged[t] for t in order if t in merged]
    (out_dir / "results.json").write_text(json.dumps(rows, indent=1, default=str))
    (out_dir / "summary.json").write_text(json.dumps(summarize_groups(rows), indent=1))
    return rows


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Benchmark automatic peer selection against cited reference sets.")
    p.add_argument("--out", default="benchmark/results/latest")
    p.add_argument("--only", nargs="*", help="run these tickers only")
    p.add_argument("--merge", action="store_true", help="with --only: replace those rows in the saved results")
    args = p.parse_args(argv)
    entries = load_reference()
    if args.only:
        entries = [e for e in entries if e.ticker in set(args.only)]
    run_benchmark(entries, ROOT / args.out, merge=args.merge)


if __name__ == "__main__":
    main()
