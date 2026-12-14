"""Tune the peer-score weights on the benchmark's tuning split; report them on the hold-out split.

Why a separate step: re-scoring is cheap, screening is not. `collect` runs the two-stage selection once
per benchmark company and saves every candidate's raw inputs (description similarity, classification
level, size, growth, margin). `grid` then re-ranks those candidates under every weight combination in a
coarse grid, without any further market-data calls, and measures precision@10 / recall@10 against the
reference peer sets (benchmark/reference_peers.yaml).

Rules that keep this honest (D-052):
  * weights are chosen on the TUNING split only; hold-out companies are scored once, with the chosen
    weights, and reported next to the tuning numbers;
  * the objective weights industry reference sets (competitors a company names) twice as much as pay
    peer groups, which also reflect size and the talent market;
  * the grid is coarse (multiples of 5 points) and near-ties are broken towards the default weights,
    so the result is not fitted to noise in 16 companies.

Run:
  python -m comps.peers.tune collect --out benchmark/results/step2_tuning
  python -m comps.peers.tune grid    --out benchmark/results/step2_tuning
"""

from __future__ import annotations

import argparse
import itertools
import json
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from comps.peers.benchmark import ROOT, K, RefEntry, _key, load_reference, overlap
from comps.peers.select import (
    CLASS_CREDIT,
    LEVEL_LABEL,
    PeerConfig,
    ScoreWeights,
    business_closeness,
    gap_closeness,
    size_closeness,
)

LABEL_LEVEL = {v: k for k, v in LEVEL_LABEL.items()}
REF_WEIGHT = {"industry": 2.0, "pay": 1.0}           # objective weight per reference type


# ============================================================================================
# Collect (needs market data; run once)
# ============================================================================================

def collect(entries: list[RefEntry], out_dir: Path) -> pd.DataFrame:
    from comps.data.fetch import YFinanceProvider
    from comps.data.fx import YFinanceFxProvider
    from comps.peers.embeddings import load_descriptions
    from comps.peers.select import select_peers
    from comps.peers.universe import load_universe

    universe, provider, fx = load_universe(), YFinanceProvider(), YFinanceFxProvider()
    descriptions = load_descriptions()
    comp = universe.companies
    rows, meta = [], {}
    for e in entries:
        try:
            sel = select_peers(e.ticker, PeerConfig(top_n=K, min_peers=K), universe=universe, provider=provider,
                               fx_provider=fx, descriptions=descriptions)
        except Exception as exc:
            print(f"{e.ticker:<11} ERROR {exc}", flush=True)
            continue
        t = sel.target
        refs = set()
        for p in e.peers:
            key, _ = _key(universe, p.ticker) if p.listed else (None, None)
            if key and key != t.company_key:
                refs.add(key)
        meta[e.ticker] = {"split": e.split, "ref_type": e.ref_type, "refs": sorted(refs),
                          "sim_low": sel.pool.sim_low, "sim_high": sel.pool.sim_high,
                          "band": list(sel.band_x),      # applied size band (size floor included, D-055)
                          "target_growth": t.screening.revenue_growth, "target_margin": t.screening.ebitda_margin}
        for sym, r in sel.candidates.iterrows():
            rows.append({"target": e.ticker, "symbol": sym,
                         "company_key": comp.at[sym, "company_key"] if sym in comp.index else sym,
                         "level": LABEL_LEVEL.get(r["match"]), "sim": r["description_similarity"],
                         "size_x": r["size_x"], "growth": r["revenue_growth"], "margin": r["ebitda_margin"]})
        print(f"{e.ticker:<11} {len(sel.candidates):>3} candidates, {len(refs)} reachable refs", flush=True)
    df = pd.DataFrame(rows)
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / "candidates.csv", index=False)
    (out_dir / "targets.json").write_text(json.dumps(meta, indent=1, default=str))
    return df


# ============================================================================================
# Re-score (pure)
# ============================================================================================

def _num(v):
    return None if v is None or pd.isna(v) else float(v)


def rescore(cands: pd.DataFrame, meta: dict, config: PeerConfig) -> pd.Series:
    """Score every candidate row with `config` (same formula as select.score_candidate)."""
    w = config.weights
    out = []
    for r in cands.itertuples(index=False):
        m = meta[r.target]
        b = business_closeness(_num(r.sim), m["sim_low"], m["sim_high"])
        g = gap_closeness(_num(r.growth), _num(m["target_growth"]), config.growth_tolerance)
        mg = gap_closeness(_num(r.margin), _num(m["target_margin"]), config.margin_tolerance)
        lvl = None if pd.isna(r.level) else r.level
        out.append(w.business * (b or 0) + w.classification * CLASS_CREDIT.get(lvl, 0.0)
                   + w.margin * (mg or 0) + w.growth * (g or 0)
                   + w.size * size_closeness(r.size_x, tuple(m.get("band") or config.size_band)))
    return pd.Series(out, index=cands.index)


def evaluate(cands: pd.DataFrame, meta: dict, config: PeerConfig, split: str | None = None) -> dict:
    """Mean precision/recall@10 per reference type, and the weighted objective, for one config."""
    scored = cands.assign(score=rescore(cands, meta, config))
    per = []
    for tk, g in scored.groupby("target", sort=False):
        m = meta[tk]
        if (split and m["split"] != split) or m["ref_type"] not in REF_WEIGHT or not m["refs"]:
            continue
        top = list(g.sort_values("score", ascending=False)["company_key"].head(K))
        ov = overlap(top, set(m["refs"]))
        per.append({"ticker": tk, "ref_type": m["ref_type"], **ov})
    df = pd.DataFrame(per)
    if df.empty:
        return {"n": 0}
    res = {"n": len(df)}
    for rt in REF_WEIGHT:
        d = df[df["ref_type"] == rt]
        res[f"{rt}_precision"] = float(d["precision"].mean()) if len(d) else None
        res[f"{rt}_recall"] = float(d["recall"].mean()) if len(d) else None
    wts = df["ref_type"].map(REF_WEIGHT)
    f = (df["precision"] + df["recall"]) / 2
    res["objective"] = float((f * wts).sum() / wts.sum())
    res["precision"] = float(df["precision"].mean())
    res["recall"] = float(df["recall"].mean())
    return res


GRID = {
    "business": (20, 30, 40, 50),
    "classification": (0, 10, 20, 30),
    "margin": (10, 20, 30),
    "growth": (0, 5, 10),
    "size": (5, 10, 15, 20),
    "margin_tolerance": (0.10, 0.15, 0.20),
}


def grid(cands: pd.DataFrame, meta: dict, out_dir: Path) -> dict:
    default = PeerConfig()
    results = []
    keys = list(GRID)
    for combo in itertools.product(*GRID.values()):
        p = dict(zip(keys, combo))
        total = p["business"] + p["classification"] + p["margin"] + p["growth"] + p["size"]
        scale = 100.0 / total                     # weights always add up to 100 points
        w = ScoreWeights(*(round(p[k] * scale, 1) for k in ("business", "classification", "margin", "growth", "size")))
        cfg = PeerConfig(weights=w, margin_tolerance=p["margin_tolerance"])
        r = evaluate(cands, meta, cfg, split="tune")
        dist = sum(abs(getattr(w, k) - getattr(default.weights, k)) for k in
                   ("business", "classification", "margin", "growth", "size"))
        results.append({**p, "weights": asdict(w), **r, "distance_from_default": dist})
    res = pd.DataFrame(results)
    best = res["objective"].max()
    # Near-ties (within 0.005 of the best) -> the one closest to the default weights.
    pick = res[res["objective"] >= best - 0.005].sort_values("distance_from_default").iloc[0]
    w = ScoreWeights(**pick["weights"])
    chosen = PeerConfig(weights=w, margin_tolerance=float(pick["margin_tolerance"]))
    summary = {
        "grid_size": len(res),
        "chosen": {"weights": asdict(w), "margin_tolerance": chosen.margin_tolerance},
        "tune": evaluate(cands, meta, chosen, "tune"),
        "holdout": evaluate(cands, meta, chosen, "holdout"),
        "default_before_tuning": {"tune": evaluate(cands, meta, default, "tune"),
                                  "holdout": evaluate(cands, meta, default, "holdout")},
        "top10_by_objective": res.sort_values("objective", ascending=False).head(10)
        .drop(columns=["weights"]).to_dict("records"),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    res.drop(columns=["weights"]).to_csv(out_dir / "grid.csv", index=False)
    (out_dir / "tuning.json").write_text(json.dumps(summary, indent=1, default=str))
    return summary


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Tune peer-score weights on the benchmark.")
    p.add_argument("cmd", choices=("collect", "grid"))
    p.add_argument("--out", default="benchmark/results/step2_tuning")
    p.add_argument("--only", nargs="*")
    args = p.parse_args(argv)
    out = ROOT / args.out
    if args.cmd == "collect":
        entries = load_reference()
        if args.only:
            entries = [e for e in entries if e.ticker in set(args.only)]
        collect(entries, out)
    else:
        cands = pd.read_csv(out / "candidates.csv")
        meta = json.loads((out / "targets.json").read_text())
        print(json.dumps(grid(cands, meta, out), indent=1, default=str))


if __name__ == "__main__":
    main()
