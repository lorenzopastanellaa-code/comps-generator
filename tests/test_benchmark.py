"""Benchmark metrics (comps/peers/benchmark.py): overlap, log ratio, miss reasons, summary."""

import math

import pytest

from comps.peers.benchmark import coarsest_match, log_ratio, miss_reason, overlap, summarize


def test_overlap_precision_uses_peers_returned_and_recall_uses_reachable_reference():
    sel = ["a", "b", "c", "d"]                       # only 4 peers returned
    ref = {"b", "d", "x", "y", "z"}                  # 5 reference peers in the universe
    r = overlap(sel, ref)
    assert r == {"hits": 2, "returned": 4, "reachable_ref": 5, "precision": 0.5, "recall": 0.4}


def test_overlap_only_counts_the_top_k_and_ignores_duplicates():
    sel = ["a", "a"] + [f"p{i}" for i in range(12)] + ["ref"]
    r = overlap(sel, {"ref", "a"}, k=10)
    assert r["returned"] == 10 and r["hits"] == 1     # 'ref' is ranked 14th, outside the top 10


def test_overlap_empty_inputs():
    assert overlap([], {"a"})["precision"] is None
    assert overlap(["a"], set())["recall"] is None
    assert overlap(["a"], set())["precision"] is None      # no reference set: undefined, not 0


def test_log_ratio_is_symmetric_and_rejects_nm():
    assert log_ratio(20.0, 10.0) == pytest.approx(math.log(2))
    assert log_ratio(5.0, 10.0) == pytest.approx(-math.log(2))
    assert log_ratio(10.0, 10.0) == 0.0
    for bad in [(None, 10.0), (10.0, None), (-3.0, 10.0), (10.0, 0.0), (float("nan"), 10.0)]:
        assert log_ratio(*bad) is None


def test_coarsest_match():
    tgt = {"industry": "Automobiles", "industry_group": "Automobiles & Components", "sector": "Consumer Discretionary"}
    assert coarsest_match(dict(tgt), tgt) == "industry"
    assert coarsest_match({**tgt, "industry": "Textiles"}, tgt) == "industry_group"
    assert coarsest_match({**tgt, "industry": "x", "industry_group": "Consumer Durables"}, tgt) == "sector"
    assert coarsest_match({"industry": "x", "industry_group": "y", "sector": "Industrials"}, tgt) is None


BASE = dict(listed=True, in_universe=True, selected=False, in_candidates=False, match="industry",
            last_level="industry", has_data=True, in_band=True)


@pytest.mark.parametrize("change, reason", [
    ({"selected": True}, "selected"),
    ({"listed": False}, "not listed"),
    ({"in_universe": False}, "not in universe"),
    ({"in_candidates": True}, "ranked below top 10"),
    ({"match": None}, "different sector"),
    ({"match": "sector", "last_level": "industry"}, "tier not reached"),
    ({"match": "industry_group", "last_level": "sector"}, "other filter"),
    ({"has_data": False}, "no market data"),
    ({"in_band": False}, "outside size band"),
    ({}, "other filter"),
])
def test_miss_reason_follows_funnel_order(change, reason):
    assert miss_reason(**{**BASE, **change}) == reason


def test_miss_reason_earlier_step_wins():
    # a private company in another sector is 'not listed', not 'different sector'
    assert miss_reason(**{**BASE, "listed": False, "match": None}) == "not listed"


def test_summarize():
    rows = [
        {"precision": 0.2, "recall": 0.5, "algo_lr_ev_ebitda_ltm": math.log(3), "ref_lr_ev_ebitda_ltm": 0.1},
        {"precision": 0.4, "recall": None, "algo_lr_ev_ebitda_ltm": -0.2, "ref_lr_ev_ebitda_ltm": None},
    ]
    s = summarize(rows)
    assert s["mean_precision"] == pytest.approx(0.3) and s["mean_recall"] == pytest.approx(0.5)
    assert s["algo_median_abs_lr_ev_ebitda_ltm"] == pytest.approx((math.log(3) + 0.2) / 2)
    assert s["algo_share_off_2x_ev_ebitda_ltm"] == 0.5
    assert s["ref_n_ev_ebitda_ltm"] == 1


def test_summarize_groups_splits_by_reference_type_and_split():
    from comps.peers.benchmark import summarize_groups
    rows = [
        {"ref_type": "industry", "split": "tune", "precision": 0.6, "recall": 0.5},
        {"ref_type": "pay", "split": "holdout", "precision": 0.2, "recall": 0.1},
        {"ref_type": "none", "split": "tune", "precision": None, "recall": None, "algo_lr_ev_ebitda_ltm": 1.0},
    ]
    g = summarize_groups(rows)
    assert set(g) == {"all", "ref_type=industry", "ref_type=none", "ref_type=pay", "split=holdout", "split=tune"}
    assert g["all"]["mean_precision"] == pytest.approx(0.4)          # 'none' row has no overlap score
    assert g["split=tune"]["mean_precision"] == pytest.approx(0.6)
    assert g["ref_type=none"]["algo_n_ev_ebitda_ltm"] == 1


def test_reference_file_is_complete_and_cited():
    from comps.peers.benchmark import load_reference
    entries = load_reference()
    assert len(entries) >= 30
    for e in entries:
        assert e.ref_type in {"industry", "pay", "none"} and e.split in {"tune", "holdout"}
        if e.ref_type != "none":
            assert e.url.startswith("http") and e.excerpt and e.document, e.ticker
            assert e.peers and all(p.ticker or not p.listed for p in e.peers), e.ticker
    assert sum(e.split == "holdout" and e.ref_type != "none" for e in entries) >= 6


# --- two-stage selection (Step 2) -----------------------------------------------------------------

from comps.peers.benchmark import pool_miss_reason  # noqa: E402

POOL_BASE = dict(listed=True, in_universe=True, selected=False, in_candidates=False, prefiltered=True,
                 in_scope=True, pooled=True, screened=True, has_data=True, in_band=True)


@pytest.mark.parametrize("change, reason", [
    ({"selected": True}, "selected"),
    ({"listed": False}, "not listed"),
    ({"in_universe": False}, "not in universe"),
    ({"in_candidates": True}, "ranked below top 10"),
    ({"prefiltered": False}, "size pre-filter"),
    ({"pooled": False}, "not in pool"),
    ({"pooled": False, "in_scope": False}, "outside sector scope"),
    ({"screened": False}, "pool cap"),
    ({"has_data": False}, "no market data"),
    ({"in_band": False}, "outside size band"),
    ({}, "other filter"),
])
def test_pool_miss_reason_follows_funnel_order(change, reason):
    assert pool_miss_reason(**{**POOL_BASE, **change}) == reason


def test_tuning_rescore_matches_selection_score_and_ranks():
    import pandas as pd

    from comps.peers.select import PeerConfig, score_candidate, business_closeness
    from comps.peers.tune import evaluate, rescore

    meta = {"T": {"split": "tune", "ref_type": "industry", "refs": ["b|X"], "sim_low": 0.5, "sim_high": 0.9,
                  "target_growth": 0.1, "target_margin": 0.3}}
    cands = pd.DataFrame([
        {"target": "T", "symbol": "A", "company_key": "a|X", "level": "industry", "sim": 0.55, "size_x": 1.0,
         "growth": 0.1, "margin": 0.1},
        {"target": "T", "symbol": "B", "company_key": "b|X", "level": "sector", "sim": 0.9, "size_x": 0.5,
         "growth": 0.1, "margin": 0.3},
    ])
    cfg = PeerConfig()
    s = rescore(cands, meta, cfg)
    expected_b = score_candidate(business_closeness(0.9, 0.5, 0.9), "sector", 0.5, 0.1, 0.3, 0.1, 0.3, cfg)["score"]
    assert s.iloc[1] == pytest.approx(expected_b)       # same formula as the live selection
    assert s.iloc[1] > s.iloc[0]                        # business model + margin beat the industry label
    r = evaluate(cands, meta, cfg, split="tune")
    assert r["n"] == 1 and r["industry_precision"] == 0.5 and r["industry_recall"] == 1.0
    assert evaluate(cands, meta, cfg, split="holdout") == {"n": 0}
