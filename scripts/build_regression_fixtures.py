"""Build the frozen fixtures for tests/test_regression_benchmark.py.

What this does
--------------
Runs the production two-stage peer selection (comps.peers.select.select_peers) once for each of the 32
benchmark companies (benchmark/reference_peers.yaml) and freezes, per company:

  * INPUTS   the target's profile and every screened candidate's raw scoring inputs (classification,
             market cap in USD, EBITDA margin, revenue growth, description similarity, route, flags),
             plus the applied size band and the description-similarity calibration of the pool;
  * OUTPUTS  what the production code produced from them: the automatic top 10 (order and scores),
             the alternative peer sets offered, the screen-level comparability verdict,
             precision@10 / recall@10 against the reference peers, and, for a handful of companies, the
             full-comps comparability verdict on recorded (already USD-converted) company data.

The tests then rebuild a PeerSelection from the INPUTS with the production scoring, ranking, alternatives
and comparability functions and compare with the recorded OUTPUTS, without market data. A change to scoring
weights, tolerances, the size floor, the ranking, the alternative rules or the comparability thresholds that
alters a result for a known company fails a test: that must be a conscious decision (re-run this script,
read the diff, say why in DECISIONS.md), not an accident.

This script is the ONLY thing in the regression suite that needs market data. It reads the local 24h
market-data cache (cache/comps_cache.sqlite), the local universe and the local description vectors, and by
default it never touches the network: a cache miss aborts the run without writing anything. Use
``--allow-network`` only if you accept fresh Yahoo calls (and stop if Yahoo rate-limits).

Usage (from the repository root, with the virtual environment active)
    export HF_HOME="$PWD/cache/hf"
    python scripts/build_regression_fixtures.py                 # all 32 companies, cache only
    python scripts/build_regression_fixtures.py --only AAPL KO  # a subset (merged into the existing files)
    python scripts/build_regression_fixtures.py --check         # recompute and diff, write nothing

Outputs (tests/fixtures/regression/)
    _meta.json        generation date, weights and constants, aggregates by split, published numbers
    <TICKER>.json     one file per company (candidate rows one per line, so diffs stay readable)
    full_comps.json   target + peer company data and comparability verdicts for a few illustrative companies

The replay helpers (``rebuild_selection``, ``expected_outputs``, ...) are pure and import no market-data
code at module level; the tests import them from this file.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from comps.calc.comparability import ComparabilityConfig, assess_comps, assess_screen  # noqa: E402
from comps.calc.multiples import CompsConfig, build_comps  # noqa: E402
from comps.data.models import CompanyData, FxInfo, ScreeningData  # noqa: E402
from comps.peers.alternatives import build_alternatives  # noqa: E402
from comps.peers.benchmark import K, overlap, summarize_groups  # noqa: E402
from comps.peers.select import (  # noqa: E402
    CANDIDATE_COLUMNS,
    LEVEL_LABEL,
    PeerConfig,
    PeerSelection,
    TargetProfile,
    business_closeness,
    match_level,
    score_candidate,
)

FIXTURE_DIR = ROOT / "tests" / "fixtures" / "regression"
SCHEMA = 1
SCORE_DECIMALS = 2          # scores are stored to 2 decimals (the spec asks for at least 1)
RATIO_DECIMALS = 3
N_PEERS = K                 # the benchmark and the step-3 report use the top 10

# Companies whose full comps (target + 10 automatic peers, USD) are recorded for the full-comps verdicts.
# Chosen to show every route to a verdict: ok (ULVR.L); caution by a peer set that mixes kinds of
# business (KO, D-068); caution by growth gap; caution by valuation gap; poor by an extreme valuation
# gap; poor by a fundamentals gap plus a valuation-side gap.
FULL_COMPS_TICKERS = ("ULVR.L", "KO", "HON", "AAPL", "TSLA", "NOVO-B.CO")

# What the published benchmark reports for the automatic list (benchmark/results/step3, DECISIONS D-052).
PUBLISHED = {"tune": (0.41, 0.36), "holdout": (0.39, 0.34), "all": (0.40, 0.35)}


# ============================================================================================
# Pure helpers (used by the tests)
# ============================================================================================

def _r(v, nd: int = 6):
    """Round a float for storage; None / NaN -> None."""
    if v is None:
        return None
    v = float(v)
    return None if math.isnan(v) else round(v, nd)


def make_config(fx_meta: dict | None = None) -> PeerConfig:
    """The production configuration the benchmark ran with (top_n = min_peers = 10, default weights)."""
    return PeerConfig(top_n=N_PEERS, min_peers=N_PEERS)


def rebuild_selection(fx: dict, config: PeerConfig | None = None) -> PeerSelection:
    """A PeerSelection from a company fixture, scored with the PRODUCTION functions (no market data).

    Mirrors the row construction of comps.peers.select.select_peers (stage 2): match level, business
    closeness, score_candidate with the applied band, then the same sort order.
    """
    config = config or make_config()
    t = fx["target"]
    scr = ScreeningData(t["symbol"], t["name"], "USD", t["market_cap_usd"], t["revenue_growth"],
                        t["ebitda_margin"], "fixture")
    target = TargetProfile(t["ticker"], t["name"], t.get("country"), t["sector"], t["industry_group"],
                           t["industry"], t["company_key"], scr, t["market_cap_usd"], t["symbol"])
    lo_usd, hi_usd = t["band_usd"]
    band = (lo_usd / target.market_cap_usd, config.size_band[1])      # as in select_peers
    pool = fx["pool"]
    rows = []
    for c in fx["candidates"]:
        info = {k: c[k] for k in ("sector", "industry_group", "industry")}
        level = match_level(info, target)
        ratio = c["market_cap_usd"] / target.market_cap_usd
        biz = business_closeness(c["sim"], pool["sim_low"], pool["sim_high"])
        s = score_candidate(biz, level, ratio, c["revenue_growth"], c["ebitda_margin"],
                            target.screening.revenue_growth, target.screening.ebitda_margin, config, band)
        rows.append({"ticker": c["symbol"], "name": c["name"], "country": c.get("country"), **info,
                     "match": "Curated" if c.get("curated") else "Manually added" if c.get("manual")
                     else LEVEL_LABEL[level],
                     "route": c["route"], "market_cap_usd": c["market_cap_usd"], "size_x": ratio,
                     "revenue_growth": c["revenue_growth"], "ebitda_margin": c["ebitda_margin"],
                     "description_similarity": c["sim"], **s, "manual": bool(c.get("manual")),
                     "curated": bool(c.get("curated")), "flags": c.get("flags", ""), "rationale": ""})
    df = pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)
    if not df.empty:
        df["_dist"] = df["size_x"].map(lambda r: abs(math.log(r)))
        df = df.sort_values(["curated", "score", "_dist"], ascending=[False, False, True]).drop(columns="_dist")
    df["curated"] = df["curated"].astype(bool)
    df["manual"] = df["manual"].astype(bool)
    df = df.set_index("ticker")
    return PeerSelection(target, df, [], config, date.fromisoformat(fx["as_of"]), [], None, True, None,
                         frozenset(), (lo_usd, hi_usd), bool(t["size_floor_applied"]), ())


def _alt_dict(sel: PeerSelection, max_sets: int) -> dict[str, list[str]]:
    return {o.key: list(o.tickers) for o in build_alternatives(sel, N_PEERS, max_sets=max_sets)}


def expected_outputs(sel: PeerSelection, fx: dict) -> dict:
    """Everything the tests pin, computed from a rebuilt selection with production code."""
    top = sel.top(N_PEERS)
    key_of = {c["symbol"]: c["company_key"] for c in fx["candidates"]}
    ov = overlap([key_of[tk] for tk in top.index], set(fx["reference_keys"]))
    screen = assess_screen(sel.target.screening.ebitda_margin, sel.target.screening.revenue_growth, top)
    return {
        "n_candidates": int(len(sel.candidates)),
        "top10": [[tk, _r(top.at[tk, "score"], SCORE_DECIMALS)] for tk in top.index],
        "alternatives": _alt_dict(sel, 2),
        "alternatives_all_rules": _alt_dict(sel, 3),
        "screen_level": screen.level,
        "hits": ov["hits"], "returned": ov["returned"], "reachable_ref": ov["reachable_ref"],
        "precision": _r(ov["precision"], 6), "recall": _r(ov["recall"], 6),
    }


def aggregate(rows: list[dict]) -> dict:
    """Mean precision / recall by split and overall, with the benchmark's own summary function."""
    g = summarize_groups(rows)
    out = {}
    for name, key in (("tune", "split=tune"), ("holdout", "split=holdout"), ("all", "all")):
        s = g[key]
        # number of companies with a reference set behind the mean
        n = sum(1 for r in rows if r.get("precision") is not None and (name == "all" or r["split"] == name))
        out[name] = {"n": n, "precision": s["mean_precision"], "recall": s["mean_recall"]}
    return out


# ---- CompanyData (de)serialisation for the full-comps cases ---------------------------------------------

_DATE_FIELDS = ("balance_sheet_date", "ltm_period_end", "last_fiscal_year_end", "data_date")


def company_to_json(c: CompanyData) -> dict:
    d = dataclasses.asdict(c)
    for k in _DATE_FIELDS:
        d[k] = d[k].isoformat() if d[k] else None
    d["fetched_at"] = d["fetched_at"].isoformat()
    d["warnings"] = list(d["warnings"])
    if d["fx"]:
        d["fx"]["fx_date"] = d["fx"]["fx_date"].isoformat()
        d["fx"]["rate_dates"] = [x.isoformat() for x in d["fx"]["rate_dates"]]
    return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in d.items()}


def company_from_json(d: dict) -> CompanyData:
    d = dict(d)
    for k in _DATE_FIELDS:
        d[k] = date.fromisoformat(d[k]) if d[k] else None
    d["fetched_at"] = datetime.fromisoformat(d["fetched_at"])
    d["warnings"] = tuple(d["warnings"])
    if d["fx"]:
        fx = dict(d["fx"])
        fx["fx_date"] = date.fromisoformat(fx["fx_date"])
        fx["rate_dates"] = tuple(date.fromisoformat(x) for x in fx["rate_dates"])
        d["fx"] = FxInfo(**fx)
    return CompanyData(**d)


def comps_verdict(case: dict, comp_config: ComparabilityConfig | None = None) -> dict:
    """Full-comps comparability verdict for a recorded case (target + peers, USD)."""
    target = company_from_json(case["target"])
    peers = [company_from_json(p) for p in case["peers"]]
    check = assess_comps(build_comps(peers, target, CompsConfig()), comp_config)
    return {
        "level": check.level,
        "n_peers": len(peers),
        "findings": {f.key: {"severity": f.severity, "gap": _r(f.gap, RATIO_DECIMALS)} for f in check.findings},
        "unmeasured": list(check.unmeasured),
    }


# ============================================================================================
# Fixture I/O
# ============================================================================================

def _dump_company(fx: dict) -> str:
    """Pretty JSON, but one candidate row per line so a diff shows exactly which row changed."""
    head = {k: v for k, v in fx.items() if k != "candidates"}
    text = json.dumps(head, indent=1, sort_keys=False)
    rows = ",\n".join("  " + json.dumps(c, separators=(", ", ": ")) for c in fx["candidates"])
    return text[:-2] + ',\n "candidates": [\n' + rows + "\n ]\n}\n"


def load_fixtures(directory: Path = FIXTURE_DIR) -> dict[str, dict]:
    out = {}
    for p in sorted(directory.glob("*.json")):
        if p.name in ("_meta.json", "full_comps.json"):
            continue
        out[p.stem] = json.loads(p.read_text())
    return out


# ============================================================================================
# Generation (market-data cache; not imported by the tests)
# ============================================================================================

def _providers(allow_network: bool):
    from comps.data.cache import Cache
    from comps.data.fetch import UNKNOWN_KEY, DataFetchError, YFinanceProvider
    from comps.data.fx import YFinanceFxProvider

    class CacheOnlyProvider(YFinanceProvider):
        """Reads the local cache only; every miss is recorded and the run aborts before writing."""

        def __init__(self):
            super().__init__(Cache())
            self.misses: list[str] = []

        def get_raw(self, ticker, refresh=False):
            hit = self.cache.get(f"yf:raw:{ticker.strip().upper()}")
            if hit is None:
                self.misses.append(ticker)
                raise DataFetchError(f"{ticker}: not in the local cache")
            from comps.data.fetch import RawCompanyData
            return RawCompanyData.from_json(hit)

        def get_info(self, ticker, refresh=False):
            t = ticker.strip().upper()
            full = self.cache.get(f"yf:raw:{t}")
            if full is not None:
                return full["info"]
            hit = self.cache.get(f"yf:info:{t}")
            if hit is not None:
                return hit or None
            if self.cache.get(f"{UNKNOWN_KEY}{t}") is not None:     # the provider said: no such symbol
                return None
            self.misses.append(ticker)
            return None

    def no_network(*_a, **_k):
        raise RuntimeError("network disabled (cache-only run)")

    if allow_network:
        return YFinanceProvider(), YFinanceFxProvider(), None
    prov = CacheOnlyProvider()
    return prov, YFinanceFxProvider(history_fn=no_network), prov


def _load_local_universe():
    """The local universe and description vectors, whatever their age (no refresh, no download)."""
    from comps.peers.embeddings import EMBEDDINGS_PATH, DescriptionIndex
    from comps.peers.universe import ALIASES_PATH, UNIVERSE_PATH, Universe

    for p in (UNIVERSE_PATH, ALIASES_PATH, EMBEDDINGS_PATH):
        if not p.exists():
            raise SystemExit(f"missing local file {p}: build it first (python -m comps.peers.universe / embeddings)")
    return Universe(pd.read_parquet(UNIVERSE_PATH), pd.read_parquet(ALIASES_PATH)), DescriptionIndex.load(EMBEDDINGS_PATH)


def build_company(entry, sel, universe, as_of: date) -> dict:
    """The fixture of one company from a live PeerSelection."""
    from comps.peers.benchmark import _key

    t = sel.target
    comp = universe.companies
    refs = set()
    for p in entry.peers:
        key, _ = _key(universe, p.ticker) if p.listed else (None, None)
        if key and key != t.company_key:
            refs.add(key)
    lo_usd, hi_usd = sel.band_usd
    cands = []
    for sym, r in sel.candidates.iterrows():
        cands.append({
            "symbol": sym, "name": r["name"], "company_key": comp.at[sym, "company_key"] if sym in comp.index else sym,
            "country": r["country"], "sector": r["sector"], "industry_group": r["industry_group"],
            "industry": r["industry"], "market_cap_usd": round(float(r["market_cap_usd"]), 0),
            "ebitda_margin": _r(r["ebitda_margin"]), "revenue_growth": _r(r["revenue_growth"]),
            "sim": _r(r["description_similarity"], 8), "route": r["route"], "flags": r["flags"],
            "manual": bool(r["manual"]), "curated": bool(r["curated"]),
        })
    fx = {
        "ticker": entry.ticker, "split": entry.split, "ref_type": entry.ref_type, "as_of": as_of.isoformat(),
        "target": {"ticker": t.ticker, "symbol": t.symbol, "name": t.name, "country": t.country,
                   "sector": t.sector, "industry_group": t.industry_group, "industry": t.industry,
                   "company_key": t.company_key, "market_cap_usd": round(t.market_cap_usd, 0),
                   "ebitda_margin": _r(t.screening.ebitda_margin), "revenue_growth": _r(t.screening.revenue_growth),
                   "band_usd": [round(lo_usd, 0), round(hi_usd, 0)], "size_floor_applied": sel.size_floor_applied},
        "pool": {"sim_low": _r(sel.pool.sim_low, 8), "sim_high": _r(sel.pool.sim_high, 8),
                 "counts": sel.pool.counts},
        "reference_keys": sorted(refs),
        "candidates": cands,
    }
    return fx


def generate(only: list[str] | None, allow_network: bool, check: bool) -> int:
    from comps.data.fx import YFinanceFxProvider  # noqa: F401  (import check)
    from comps.peers.benchmark import load_reference
    from comps.peers.select import select_peers

    entries = load_reference()
    universe, descriptions = _load_local_universe()
    provider, fx_provider, guard = _providers(allow_network)
    as_of = date.today()
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    live_top: dict[str, list[str]] = {}
    problems = []
    built: dict[str, dict] = {}
    selections = {}
    for e in entries:
        if only and e.ticker not in only:
            continue
        sel = select_peers(e.ticker, make_config(), universe=universe, provider=provider, fx_provider=fx_provider,
                           as_of=as_of, curated=None, descriptions=descriptions)
        fx = build_company(e, sel, universe, as_of)
        fx["expected"] = expected_outputs(rebuild_selection(fx), fx)
        live = list(sel.top(N_PEERS).index)
        live_top[e.ticker] = live
        if [x[0] for x in fx["expected"]["top10"]] != live:
            problems.append(f"{e.ticker}: replay from rounded fixture differs from the live selection "
                            f"({[x[0] for x in fx['expected']['top10']]} vs {live})")
        built[e.ticker] = fx
        selections[e.ticker] = sel
        print(f"{e.ticker:<10} {len(fx['candidates']):>4} candidates  top10 ok  P={fx['expected']['precision']} "
              f"R={fx['expected']['recall']}  screen={fx['expected']['screen_level']}  "
              f"alt={list(fx['expected']['alternatives'])}", flush=True)
    if guard is not None and guard.misses:
        problems.append(f"{len(guard.misses)} cache misses (the cache is older than 24h or incomplete): "
                        f"{sorted(set(guard.misses))[:12]} ...")
    if problems:
        print("\nNOT WRITTEN:\n  " + "\n  ".join(problems))
        return 1

    # ---- full-comps cases (target + automatic top 10, converted to USD like build_from_tickers) -----
    full = {}
    from comps.data.fx import convert_company
    for tk in FULL_COMPS_TICKERS:
        if tk not in selections:
            continue
        sel = selections[tk]
        tickers = [x for x in sel.top(N_PEERS).index if x != tk]
        target = provider.fetch(tk)
        peers = []
        for p in tickers:
            try:
                peers.append(provider.fetch(p))
            except Exception as exc:
                print(f"  {tk}: peer {p} skipped ({exc})")
        fx_date = max([target.data_date] + [p.data_date for p in peers])
        t_usd = convert_company(target, "USD", fx_date, fx_provider)
        p_usd = [convert_company(p, "USD", fx_date, fx_provider) for p in peers]
        case = {"target": company_to_json(t_usd), "peers": [company_to_json(p) for p in p_usd]}
        live_check = assess_comps(build_comps(p_usd, t_usd))
        case["expected"] = comps_verdict(case)
        if case["expected"]["level"] != live_check.level:
            problems.append(f"{tk}: full-comps replay level {case['expected']['level']} != live {live_check.level}")
        full[tk] = case
        print(f"{tk:<10} full comps: {case['expected']['level']} ({len(peers)} peers)")
    if guard is not None and guard.misses:
        problems.append(f"cache misses while building full comps: {sorted(set(guard.misses))[:12]}")
    if problems:
        print("\nNOT WRITTEN:\n  " + "\n  ".join(problems))
        return 1

    # ---- merge with the files already on disk (for --only), then aggregates --------------------------
    all_fx = load_fixtures() if only else {}
    all_fx.update(built)
    order = [e.ticker for e in entries]
    all_fx = {t: all_fx[t] for t in order if t in all_fx}
    rows = [{"ticker": t, "split": f["split"], "ref_type": f["ref_type"], "precision": f["expected"]["precision"],
             "recall": f["expected"]["recall"]} for t, f in all_fx.items()]
    agg = aggregate(rows)
    for name, (p, r) in PUBLISHED.items():
        got = (round(agg[name]["precision"], 2), round(agg[name]["recall"], 2))
        flag = "" if got == (p, r) else "   <-- DIFFERS from the published number"
        print(f"aggregate {name:<8} n={agg[name]['n']:>2} P@10={agg[name]['precision']:.4f} R@10={agg[name]['recall']:.4f} "
              f"(published {p:.2f} / {r:.2f}){flag}")
    cfg = make_config()
    meta = {
        "schema": SCHEMA,
        "generated_on": date.today().isoformat(),
        "generated_by": "scripts/build_regression_fixtures.py",
        "as_of": as_of.isoformat(),
        "regenerate": "python scripts/build_regression_fixtures.py   (needs the local 24h market-data cache)",
        "weights": dataclasses.asdict(cfg.weights),
        "margin_tolerance": cfg.margin_tolerance,
        "growth_tolerance": cfg.growth_tolerance,
        "size_band": list(cfg.size_band),
        "size_floor_usd": cfg.size_floor_usd,
        "k": K,
        "comparability_config": dataclasses.asdict(ComparabilityConfig()),
        "companies": order,
        "aggregates": agg,
        "published": {k: {"precision": v[0], "recall": v[1]} for k, v in PUBLISHED.items()},
    }
    if check:
        print("--check: nothing written")
        return 0
    for t, f in all_fx.items():
        (FIXTURE_DIR / f"{t}.json").write_text(_dump_company(f))
    full_all = (load_full() if only else {}) | full
    (FIXTURE_DIR / "full_comps.json").write_text(json.dumps(full_all, indent=1) + "\n")
    meta["full_comps"] = list(full_all)
    (FIXTURE_DIR / "_meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    size = sum(p.stat().st_size for p in FIXTURE_DIR.glob("*.json"))
    print(f"wrote {len(all_fx)} company fixtures + full_comps.json + _meta.json to {FIXTURE_DIR} ({size / 1e3:,.0f} kB)")
    return 0


def load_full(directory: Path = FIXTURE_DIR) -> dict:
    p = directory / "full_comps.json"
    return json.loads(p.read_text()) if p.exists() else {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Freeze the peer-selection benchmark for the regression tests.")
    ap.add_argument("--only", nargs="*", help="rebuild these tickers only (merged into the existing files)")
    ap.add_argument("--allow-network", action="store_true", help="fetch cache misses from Yahoo (default: cache only)")
    ap.add_argument("--check", action="store_true", help="recompute everything and print, write nothing")
    args = ap.parse_args(argv)
    return generate(args.only, args.allow_network, args.check)


if __name__ == "__main__":
    raise SystemExit(main())
