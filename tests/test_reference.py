"""Curated reference data: peers_overrides.yaml and captive_finance.yaml (D-045, D-047)."""

import pytest

from comps.pipeline import resolve_curated
from comps.reference import captive_finance, case_studies, curated_peers_for, parse_overrides


def test_ferrari_has_a_curated_luxury_set_under_both_listings():
    cur = curated_peers_for("RACE.MI")
    assert cur is not None and cur.label == "Luxury peers"
    assert {"RMS.PA", "MC.PA", "CFR.SW", "MONC.MI", "KER.PA", "BC.MI", "P911.DE"} <= set(cur.peers)
    assert curated_peers_for("race") is cur                     # NYSE listing, any case
    assert "RACE.MI" not in cur.peers and len(cur.rationale) > 40


def test_no_curated_set_means_automatic_screen():
    assert curated_peers_for("AAPL") is None
    assert resolve_curated("AAPL") is None
    assert resolve_curated("RACE.MI") is None                  # default = automatic screen, never silent (D-051)
    assert resolve_curated("RACE.MI", "auto") is None
    assert resolve_curated("RACE.MI", "curated").label == "Luxury peers"   # only when explicitly chosen
    with pytest.raises(ValueError):
        resolve_curated("AAPL", "curated")
    with pytest.raises(ValueError):
        resolve_curated("AAPL", "best")


def test_override_validation():
    with pytest.raises(ValueError, match="missing rationale"):
        parse_overrides({"X": {"label": "L", "peers": ["A"]}})
    out = parse_overrides({"x.mi": {"label": "L", "rationale": "a  b\n c", "peers": ["a", "A", "x.mi"],
                                    "aliases": ["xx"]}})
    assert out["X.MI"].peers == ("A",) and out["XX"] is out["X.MI"]   # deduped, target removed
    assert out["X.MI"].rationale == "a b c"


def test_captive_finance_list_covers_the_big_automakers():
    cf = captive_finance()
    for t in ("GM", "F", "7203.T", "TM", "7267.T", "BMW.DE", "MBG.DE", "VOW3.DE"):
        assert t in cf, t
    assert cf["GM"] == "GM Financial"
    assert "RMS.PA" not in cf


def test_case_studies_come_from_the_yaml_file():
    cases = case_studies()
    assert [c.ticker for c in cases] == ["RACE.MI"]                    # listed once, not per alias
    assert cases[0].case_study == "Ferrari — auto vs luxury peers"
    out = parse_overrides({"X": {"label": "L", "rationale": "r", "peers": ["A"]}})
    assert out["X"].case_study is None                                  # optional
