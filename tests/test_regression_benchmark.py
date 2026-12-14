"""Regression tests: pin the peer selection for the 32 benchmark companies (offline, a few seconds).

Purpose. Anything that changes the automatic peer list, the alternative peer sets or the comparability
verdict of a company we know must fail a test here, so that the change is a conscious decision and not an
accident. If a change is intended, regenerate the fixtures with scripts/build_regression_fixtures.py, read
the diff of tests/fixtures/regression/, and record the reason in DECISIONS.md.

Design (the pattern of comps/peers/tune.py: collect once with market data, re-score without it).
  * Fixtures (tests/fixtures/regression/<TICKER>.json) hold, per company, the INPUTS the scoring stage
    needs: the target's profile, the applied size band (size floor included), the description-similarity
    calibration of the pool, and every screened candidate's raw inputs (classification, USD market cap,
    EBITDA margin, revenue growth, description similarity, route, flags); and the RECORDED OUTPUTS the
    production code produced from them on the generation date: the automatic top 10 with scores, the
    alternative sets offered, the screen-level comparability level, precision@10 / recall@10.
  * The tests rebuild a PeerSelection from the inputs with the PRODUCTION functions (match_level,
    business_closeness, score_candidate, the select_peers sort, PeerSelection.top, auto_option,
    build_alternatives, assess_screen, overlap, summarize_groups) and compare with the recorded outputs.
    The replay glue lives in scripts/build_regression_fixtures.py (imported here, so the generator and the
    tests cannot drift apart). No network, no cache/ folder, no universe, no embeddings are read.
  * Parametrised by company, so a failure names the company and prints expected vs actual lists.

What is pinned
  1. the automatic top 10, in order, per company;                        (test_top10_order)
  2. the scores of those 10 (tolerance 0.006 = rounding of the 2 stored decimals); (test_top10_scores)
  3. the alternative sets offered with their tickers, or their absence, for the two shipped rules and
     for all three rules (max_sets=3);                                   (test_alternatives*)
  4. the screen-level comparability level;                               (test_screen_level)
  5. precision@10 / recall@10 per company, and the tune / hold-out / all means, which must equal the
     published 0.41 / 0.36, 0.39 / 0.34, 0.40 / 0.35 (benchmark/results/step5, D-052 and D-065);
  6. the score weights, tolerances, size band, the $50bn size floor and the comparability thresholds;
     the size band applied to each company is checked against the rule of D-055;
  7. full-comps comparability verdicts (assess_comps) for six illustrative companies on recorded,
     USD-converted company data (ok, cautions and poors via different routes, including a peer that is
     not independent of the target, D-065, and a peer set that mixes kinds of business, D-068).

What cannot be pinned offline: stage 1 (the candidate pool: universe, region and size pre-filter,
description neighbours, route caps) and stage 2's data steps (market-data retrieval, FX, duplicate removal,
the reliability check on market caps). The pool needs the whole universe and the 10 MB description
vectors; here it is a frozen INPUT (the candidates that survived), exactly as in tune.py. A change to
pooling that alters the candidates is not caught by these tests; it shows up when the fixtures are
regenerated. The size floor constant and the band rule are pinned (6), their use inside select_peers is
covered by tests/test_select.py.

Sensitivity is itself tested (test_meta_*): perturbing a weight, an alternative-rule constant or a
comparability threshold inside the test changes at least one recorded result, so the suite is not
vacuous.
"""

from __future__ import annotations

import dataclasses
import functools
import importlib.util
import json
import math
import sys
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

from comps.calc.comparability import ComparabilityConfig
from comps.peers import alternatives as alt_module
from comps.peers.select import PeerConfig, ScoreWeights

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "regression"
REGEN = ("if this change is intended, re-run `python scripts/build_regression_fixtures.py` (needs the local "
         "market-data cache), review the diff of tests/fixtures/regression/ and record the decision in "
         "DECISIONS.md")
SCORE_TOL = 0.006          # scores are stored to 2 decimals
RATIO_TOL = 0.002          # comparability gaps are stored to 3 decimals


def _load_generator():
    spec = importlib.util.spec_from_file_location("build_regression_fixtures",
                                                  ROOT / "scripts" / "build_regression_fixtures.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


gen = _load_generator()


@lru_cache(maxsize=1)
def meta() -> dict:
    return json.loads((FIXTURE_DIR / "_meta.json").read_text())


@lru_cache(maxsize=None)
def fixture(ticker: str) -> dict:
    return json.loads((FIXTURE_DIR / f"{ticker}.json").read_text())


@lru_cache(maxsize=1)
def full_cases() -> dict:
    return json.loads((FIXTURE_DIR / "full_comps.json").read_text())


@lru_cache(maxsize=None)
def replay(ticker: str) -> dict:
    """Outputs recomputed from the frozen inputs with the production code (cached per company)."""
    fx = fixture(ticker)
    return gen.expected_outputs(gen.rebuild_selection(fx), fx)


TICKERS = tuple(meta()["companies"])


def _reference_yaml() -> dict:
    return yaml.safe_load((ROOT / "benchmark" / "reference_peers.yaml").read_text())["companies"]


# =============================================================================================
# Fixture integrity and pinned constants
# =============================================================================================

def test_fixtures_cover_every_benchmark_company():
    ref = _reference_yaml()
    assert len(ref) == 32
    assert list(TICKERS) == list(ref), "fixture companies differ from benchmark/reference_peers.yaml; " + REGEN
    for t in TICKERS:
        assert fixture(t)["split"] == ref[t].get("split", "tune")
        assert fixture(t)["ref_type"] == ref[t].get("ref_type", "pay")
    assert {fixture(t)["split"] for t in TICKERS} == {"tune", "holdout"}


def test_fixture_metadata_is_recorded():
    m = meta()
    assert m["schema"] == gen.SCHEMA
    assert m["generated_on"] >= "2026-12-14" and m["as_of"]
    assert m["weights"] and "regenerate" in m
    total = (FIXTURE_DIR / "_meta.json").stat().st_size + sum(p.stat().st_size for p in FIXTURE_DIR.glob("*.json"))
    assert total < 2_000_000, "fixtures should stay well under 2 MB"


def test_score_weights_are_pinned():
    w = dataclasses.asdict(PeerConfig().weights)
    assert w == meta()["weights"], (
        f"score weights changed: fixtures were generated with {meta()['weights']}, the code now has {w}. "
        f"Every top 10 may move. {REGEN}.")
    assert math.isclose(PeerConfig().weights.total, 100.0)


def test_scoring_constants_are_pinned():
    cfg, m = PeerConfig(), meta()
    assert cfg.size_floor_usd == m["size_floor_usd"] == 50e9, (
        f"the absolute size floor (D-055) changed from {m['size_floor_usd']:,.0f} to {cfg.size_floor_usd:,.0f} "
        f"USD; it decides which mega-cap peers are in range. {REGEN}.")
    assert list(cfg.size_band) == m["size_band"] == [0.1, 10.0], f"size band changed. {REGEN}."
    assert (cfg.margin_tolerance, cfg.growth_tolerance) == (m["margin_tolerance"], m["growth_tolerance"]), \
        f"margin / growth tolerance changed. {REGEN}."
    assert dataclasses.asdict(ComparabilityConfig()) == m["comparability_config"], (
        f"comparability thresholds changed (was {m['comparability_config']}). {REGEN}.")
    assert (alt_module.MIN_PEERS, alt_module.MIN_DIFFERENT_ABS, alt_module.MIN_DIFFERENT_SHARE,
            alt_module.MARGIN_WEIGHT, alt_module.GROWTH_WEIGHT, alt_module.BUSINESS_FLOOR) == (5, 3, 0.30, 2.0, 1.0, 0.25), \
        f"an alternative-set constant changed. {REGEN}."
    assert m["k"] == 10


@pytest.mark.parametrize("ticker", TICKERS)
def test_applied_band_follows_the_size_floor_rule(ticker):
    """D-055: with the default band the lower edge in USD is min(0.1 x target, $50bn); upper edge 10 x target."""
    t = fixture(ticker)["target"]
    mcap, (lo, hi) = t["market_cap_usd"], t["band_usd"]
    exp_lo = min(0.1 * mcap, 50e9)
    assert lo == pytest.approx(exp_lo, rel=1e-6), f"{ticker}: lower band edge {lo:,.0f}, rule says {exp_lo:,.0f}"
    assert hi == pytest.approx(10 * mcap, rel=1e-6)
    assert t["size_floor_applied"] == (0.1 * mcap > 50e9)
    # every frozen candidate sits inside the band the selection applied
    sizes = [c["market_cap_usd"] for c in fixture(ticker)["candidates"]]
    assert all(lo * 0.999999 <= s <= hi * 1.000001 for s in sizes)
    assert len(sizes) == fixture(ticker)["expected"]["n_candidates"]


# =============================================================================================
# Per company: top 10, scores, alternatives, screen level, precision / recall
# =============================================================================================

@pytest.mark.parametrize("ticker", TICKERS)
def test_top10_order(ticker):
    exp = [t for t, _ in fixture(ticker)["expected"]["top10"]]
    got = [t for t, _ in replay(ticker)["top10"]]
    assert got == exp, (f"{ticker}: automatic top 10 changed.\n  expected {exp}\n  got      {got}\n"
                        f"  dropped {sorted(set(exp) - set(got))}, new {sorted(set(got) - set(exp))}\n  {REGEN}.")


@pytest.mark.parametrize("ticker", TICKERS)
def test_top10_scores(ticker):
    exp, got = fixture(ticker)["expected"]["top10"], replay(ticker)["top10"]
    assert [t for t, _ in exp] == [t for t, _ in got], f"{ticker}: peers differ; see test_top10_order"
    off = [(t, e, g) for (t, e), (_, g) in zip(exp, got) if abs(e - g) > SCORE_TOL]
    assert not off, f"{ticker}: scores moved (ticker, expected, got): {off}; {REGEN}."


@pytest.mark.parametrize("ticker", TICKERS)
def test_alternatives_offered(ticker):
    """Shipped rules (industry, profile): which are offered and with which tickers, in order."""
    exp, got = fixture(ticker)["expected"]["alternatives"], replay(ticker)["alternatives"]
    assert got == exp, (f"{ticker}: alternative peer sets changed.\n  expected {exp or 'none offered'}\n"
                        f"  got      {got or 'none offered'}\n  {REGEN}.")


@pytest.mark.parametrize("ticker", TICKERS)
def test_alternatives_with_all_rules(ticker):
    """Same with max_sets=3, which also considers the 'business' rule that is not shipped by default."""
    exp, got = fixture(ticker)["expected"]["alternatives_all_rules"], replay(ticker)["alternatives_all_rules"]
    assert got == exp, (f"{ticker}: alternative sets (all three rules) changed.\n  expected {exp or 'none'}\n"
                        f"  got      {got or 'none'}\n  {REGEN}.")


@pytest.mark.parametrize("ticker", TICKERS)
def test_screen_level(ticker):
    exp, got = fixture(ticker)["expected"]["screen_level"], replay(ticker)["screen_level"]
    assert got == exp, f"{ticker}: screen-level comparability was '{exp}', now '{got}'; {REGEN}."


@pytest.mark.parametrize("ticker", TICKERS)
def test_precision_recall(ticker):
    exp, got = fixture(ticker)["expected"], replay(ticker)
    for k in ("hits", "returned", "reachable_ref"):
        assert got[k] == exp[k], f"{ticker}: {k} expected {exp[k]} got {got[k]}; {REGEN}."
    for k in ("precision", "recall"):
        if exp[k] is None:
            assert got[k] is None, f"{ticker}: {k} should be undefined (no reference set), got {got[k]}"
        else:
            assert got[k] == pytest.approx(exp[k], abs=1e-6), f"{ticker}: {k}@10 expected {exp[k]:.4f} got {got[k]}; {REGEN}."


# =============================================================================================
# Aggregates: must equal the published numbers
# =============================================================================================

def _rows():
    return [{"ticker": t, "split": fixture(t)["split"], "ref_type": fixture(t)["ref_type"],
             "precision": replay(t)["precision"], "recall": replay(t)["recall"]} for t in TICKERS]


def test_aggregates_match_recorded_and_published_numbers():
    agg = gen.aggregate(_rows())
    rec = meta()["aggregates"]
    published = {"tune": (0.41, 0.36), "holdout": (0.39, 0.34), "all": (0.40, 0.35)}   # D-052; D-065 (step5 report)
    n = {"tune": 16, "holdout": 9, "all": 25}
    for split in ("tune", "holdout", "all"):
        assert agg[split]["n"] == n[split], f"{split}: companies with a reference set {agg[split]['n']}, expected {n[split]}"
        assert agg[split]["precision"] == pytest.approx(rec[split]["precision"], abs=1e-9), \
            f"{split} precision@10 {agg[split]['precision']:.4f} vs recorded {rec[split]['precision']:.4f}; {REGEN}."
        assert agg[split]["recall"] == pytest.approx(rec[split]["recall"], abs=1e-9), \
            f"{split} recall@10 {agg[split]['recall']:.4f} vs recorded {rec[split]['recall']:.4f}; {REGEN}."
        p, r = published[split]
        assert (round(agg[split]["precision"], 2), round(agg[split]["recall"], 2)) == (p, r), (
            f"{split}: precision/recall@10 {agg[split]['precision']:.3f} / {agg[split]['recall']:.3f} no longer "
            f"round to the published {p:.2f} / {r:.2f}. If the new numbers are better or worse on purpose, "
            f"update the published numbers in the docs and DECISIONS.md, then {REGEN}.")


# =============================================================================================
# Full-comps comparability verdicts on recorded company data
# =============================================================================================

FULL = tuple(json.loads((FIXTURE_DIR / "full_comps.json").read_text()))


def test_full_comps_cases_span_every_level():
    levels = {full_cases()[t]["expected"]["level"] for t in FULL}
    assert levels == {"ok", "caution", "poor"}, "illustrative cases should show ok, caution and poor"


@pytest.mark.parametrize("ticker", FULL)
def test_full_comps_verdict(ticker):
    case = full_cases()[ticker]
    exp, got = case["expected"], gen.comps_verdict(case)
    assert got["level"] == exp["level"], (f"{ticker}: full-comps comparability was '{exp['level']}', now "
                                          f"'{got['level']}'; findings {got['findings']}. {REGEN}.")
    sev = lambda d: {k: v["severity"] for k, v in d["findings"].items()}      # noqa: E731
    assert sev(got) == sev(exp), f"{ticker}: finding severities changed.\n  expected {sev(exp)}\n  got      {sev(got)}\n  {REGEN}."
    for k, v in exp["findings"].items():
        if v["gap"] is not None:
            assert got["findings"][k]["gap"] == pytest.approx(v["gap"], abs=RATIO_TOL), f"{ticker}: {k} gap moved; {REGEN}."
    assert got["unmeasured"] == exp["unmeasured"] and got["n_peers"] == exp["n_peers"]


# =============================================================================================
# Meta: the suite must be sensitive (a perturbation changes a recorded result)
# =============================================================================================

def _top10s(config: PeerConfig) -> dict[str, list[str]]:
    return {t: list(gen.rebuild_selection(fixture(t), config).top(10).index) for t in TICKERS}


def test_meta_unperturbed_replay_reproduces_every_top10():
    assert _top10s(PeerConfig(top_n=10, min_peers=10)) == {t: [x for x, _ in fixture(t)["expected"]["top10"]] for t in TICKERS}


@pytest.mark.parametrize("field,value", [("business", 30.0), ("classification", 25.0), ("margin", 11.0),
                                         ("growth", 15.0), ("size", 11.0)])
def test_meta_changing_any_weight_changes_some_top10(field, value):
    w = dataclasses.replace(PeerConfig().weights, **{field: value})
    moved = [t for t, top in _top10s(PeerConfig(top_n=10, min_peers=10, weights=w)).items()
             if top != [x for x, _ in fixture(t)["expected"]["top10"]]]
    assert moved, f"changing the {field} weight to {value} did not change any of the 32 top 10s: the suite is blind to it"


def test_meta_a_tolerance_change_changes_some_top10():
    cfg = PeerConfig(top_n=10, min_peers=10, margin_tolerance=0.10)
    moved = [t for t, top in _top10s(cfg).items() if top != [x for x, _ in fixture(t)["expected"]["top10"]]]
    assert moved, "halving the margin tolerance did not change any top 10"


def test_meta_alternative_rule_constants_change_some_alternative_set(monkeypatch):
    base = {t: fixture(t)["expected"]["alternatives_all_rules"] for t in TICKERS}

    def changed(profile_kwargs=None, **patch):
        with monkeypatch.context() as m:
            for k, v in patch.items():
                m.setattr(alt_module, k, v)
            if profile_kwargs:      # the profile ranker binds its constants as default arguments
                label, fn, how = alt_module.RULES["profile"]
                m.setitem(alt_module.RULES, "profile", (label, functools.partial(fn, **profile_kwargs), how))
            return [t for t in TICKERS if gen.expected_outputs(gen.rebuild_selection(fixture(t)), fixture(t))
                    ["alternatives_all_rules"] != base[t]]

    assert changed({"business_floor": 0.6}), "raising the profile rule's business floor changed no alternative set"
    assert changed({"margin_weight": 0.5}), "changing the profile rule's margin weight changed no alternative set"
    assert changed(MIN_DIFFERENT_ABS=6), "requiring more new names changed no alternative set"


def test_meta_comparability_thresholds_change_some_verdict():
    changed_screen = []
    for t in TICKERS:
        fx = fixture(t)
        sel = gen.rebuild_selection(fx)
        from comps.calc.comparability import assess_screen
        tgt = sel.target.screening
        lvl = assess_screen(tgt.ebitda_margin, tgt.revenue_growth, sel.top(10),
                            ComparabilityConfig(margin_gap_pts=5.0, growth_gap_pts=5.0)).level
        if lvl != fx["expected"]["screen_level"]:
            changed_screen.append(t)
    assert changed_screen, "tightening the screen thresholds changed no screen-level verdict"
    changed_full = [t for t in FULL if gen.comps_verdict(full_cases()[t], ComparabilityConfig(valuation_ratio=1.05, valuation_ratio_extreme=1.1))["level"]
                    != full_cases()[t]["expected"]["level"]]
    assert changed_full, "tight valuation thresholds changed no full-comps verdict"
