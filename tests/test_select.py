"""Peer scoring and selection (offline: stub provider, stub FX, synthetic universe)."""

import math
from datetime import date

import pandas as pd
import pytest

from comps.data.fetch import screening_from_info
from comps.data.fx import FxQuote
from comps.data.models import ScreeningData
from comps.peers.select import (
    PeerConfig,
    PeerSelectionError,
    gap_closeness,
    score_candidate,
    select_peers,
    size_closeness,
)
from comps.peers.universe import Universe

COLS = ["name", "sector", "industry_group", "industry", "exchange", "market", "country", "currency",
        "market_cap", "isin", "delisted"]


def row(name, sector, group, industry, country, cap="Large Cap", suffix_market="New York Stock Exchange"):
    return (name, sector, group, industry, "X", suffix_market, country, "USD", cap, None, False)


CD, AUTO_G, AUTOS = "Consumer Discretionary", "Automotive", "Automobiles"


def make_universe() -> Universe:
    rows = {
        "TGT": row("Target Motors", CD, AUTO_G, AUTOS, "United States"),
        "AUT1": row("Auto One", CD, AUTO_G, AUTOS, "United States"),
        "AUT2": row("Auto Two", CD, AUTO_G, AUTOS, "United States"),
        "AUT3": row("Auto Three", CD, AUTO_G, AUTOS, "United States"),
        "HUGE": row("Huge Auto", CD, AUTO_G, AUTOS, "United States", cap="Mega Cap"),
        "TINY": row("Tiny Auto", CD, AUTO_G, AUTOS, "United States", cap="Micro Cap"),
        "PART1": row("Parts One", CD, AUTO_G, "Auto Parts", "United States"),
        "PART2": row("Parts Two", CD, AUTO_G, "Auto Parts", "United States"),
        "LUX1": row("Luxury One", CD, "Textiles & Apparel", "Apparel & Luxury Goods", "United States"),
        "FOOD": row("Food Co", "Consumer Staples", "Food, Drinks & Tobacco", "Food Products", "United States"),
        "EUAUTO.DE": row("Euro Auto", CD, AUTO_G, AUTOS, "Germany", suffix_market="XETRA"),
    }
    return Universe.from_raw(pd.DataFrame.from_dict(rows, orient="index", columns=COLS))


class StubProvider:
    name = "stub"

    def __init__(self, data: dict[str, tuple]):
        self.data = data
        self.calls: list[str] = []

    def screen(self, ticker, refresh=False):
        self.calls.append(ticker)
        if ticker not in self.data:
            return None
        mcap, growth, margin, *ccy = self.data[ticker]
        return ScreeningData(ticker, ticker, ccy[0] if ccy else "USD", mcap, growth, margin, "stub")

    def fetch(self, ticker, refresh=False):
        raise NotImplementedError


class StubFx:
    name = "stub"

    def rate(self, base, quote, as_of):
        return FxQuote(base, quote, {"EUR": 1.10}.get(base, 1.0), as_of, "stub")


DATA = {
    "TGT": (100e9, 0.10, 0.20),
    "AUT1": (100e9, 0.10, 0.20),      # identical twin
    "AUT2": (50e9, 0.05, 0.15),
    "AUT3": (200e9, None, 0.20),      # growth missing
    "HUGE": (1000e9, 0.10, 0.20),     # 10x -> out of band
    "TINY": (0.1e9, 0.10, 0.20),      # bucket pre-filter removes it (never screened)
    "PART1": (80e9, 0.10, 0.20),
    "PART2": (120e9, 0.10, 0.20),
    "LUX1": (90e9, 0.10, 0.40),
    "FOOD": (100e9, 0.10, 0.20),
    "EUAUTO.DE": (100e9, 0.10, 0.20, "EUR"),   # EUR 100bn = USD 110bn
}


def run(**kw):
    cfg = kw.pop("config", PeerConfig(min_peers=3))
    provider = kw.pop("provider", StubProvider(DATA))
    return select_peers("TGT", cfg, universe=make_universe(), provider=provider, fx_provider=StubFx(),
                        as_of=date(2026, 12, 11), **kw)


# --- scoring math -------------------------------------------------------------------------------

def test_size_closeness():
    band = (0.25, 4.0)
    assert size_closeness(1.0, band) == 1.0
    assert size_closeness(4.0, band) == pytest.approx(0.0)
    assert size_closeness(0.25, band) == pytest.approx(0.0)
    assert size_closeness(2.0, band) == pytest.approx(0.5)      # log scale: halfway to 4x
    assert size_closeness(0.5, band) == pytest.approx(0.5)      # symmetric
    assert size_closeness(10.0, band) == 0.0


def test_gap_closeness():
    assert gap_closeness(0.10, 0.10, 0.20) == 1.0
    assert gap_closeness(0.20, 0.10, 0.20) == pytest.approx(0.5)
    assert gap_closeness(0.50, 0.10, 0.20) == 0.0
    assert gap_closeness(None, 0.10, 0.20) is None


def test_score_components_sum_to_100_for_perfect_match():
    s = score_candidate("industry", 1.0, 0.1, 0.2, 0.1, 0.2, PeerConfig())
    assert s == {"pts_industry": 40, "pts_size": 20, "pts_growth": 20, "pts_margin": 20, "score": 100}


def test_score_industry_levels_and_missing_data():
    cfg = PeerConfig()
    assert score_candidate("industry_group", 1, 0.1, 0.2, 0.1, 0.2, cfg)["pts_industry"] == 25
    assert score_candidate("sector", 1, 0.1, 0.2, 0.1, 0.2, cfg)["pts_industry"] == 10
    assert score_candidate(None, 1, 0.1, 0.2, 0.1, 0.2, cfg)["pts_industry"] == 0
    s = score_candidate("industry", 1, None, 0.2, 0.1, 0.2, cfg)
    assert s["pts_growth"] == 0 and s["score"] == 80


# --- selection funnel -----------------------------------------------------------------------------

def test_industry_first_stops_when_enough_peers():
    sel = run()   # min_peers=3: AUT1, AUT2, AUT3, EUAUTO.DE pass at industry level
    assert sel.levels_used == ["industry"]
    assert set(sel.candidates.index) == {"AUT1", "AUT2", "AUT3", "EUAUTO.DE"}
    assert "TGT" not in sel.candidates.index         # target never its own peer
    assert "HUGE" not in sel.candidates.index        # outside 0.25x-4x


def test_ranking_and_breakdown():
    sel = run()
    c = sel.candidates
    assert c.index[0] == "AUT1"                       # identical twin ranks first
    assert c.loc["AUT1", "score"] == pytest.approx(100)
    assert c.loc["AUT3", "pts_growth"] == 0           # missing growth earns nothing
    assert c.loc["AUT3", "pts_size"] == pytest.approx(20 * (1 - math.log(2) / math.log(4)))
    assert list(c["score"]) == sorted(c["score"], reverse=True)
    assert "same industry" in c.loc["AUT1", "rationale"]


def test_fx_applied_before_size_comparison():
    sel = run()
    assert sel.candidates.loc["EUAUTO.DE", "market_cap_usd"] == pytest.approx(110e9)
    assert sel.candidates.loc["EUAUTO.DE", "size_x"] == pytest.approx(1.1)


def test_widens_to_industry_group_then_sector():
    sel = run(config=PeerConfig(min_peers=7))
    assert sel.levels_used == ["industry", "industry_group", "sector"]
    c = sel.candidates
    assert c.loc["PART1", "match"] == "Industry group" and c.loc["PART1", "pts_industry"] == 25
    assert c.loc["LUX1", "match"] == "Sector" and c.loc["LUX1", "pts_industry"] == 10
    assert "FOOD" not in c.index                       # other sector never included automatically
    assert len(c) == 7 and not any("Only" in w for w in sel.warnings)
    assert any(w.startswith("Search widened to sector level: just 4 same-industry") for w in sel.warnings)


def test_no_widening_warning_when_industry_suffices():
    sel = run(config=PeerConfig(min_peers=3))
    assert sel.levels_used == ["industry"]
    assert not any("widened" in w for w in sel.warnings)


def test_bucket_prefilter_avoids_screening_tiny_companies():
    provider = StubProvider(DATA)
    run(provider=provider)
    assert "TINY" not in provider.calls


def test_region_filter():
    sel = run(config=PeerConfig(min_peers=1, region="Europe"))
    assert list(sel.candidates.index) == ["EUAUTO.DE"]


def test_custom_size_band():
    sel = run(config=PeerConfig(min_peers=2, size_band=(0.8, 1.25)))
    assert set(sel.candidates.index) == {"AUT1", "EUAUTO.DE"}     # AUT2 (0.5x), AUT3 (2x) out
    # Same band, but 2 automakers < min_peers=3 -> widens to industry group (parts makers in band)
    sel = run(config=PeerConfig(min_peers=3, size_band=(0.8, 1.25)))
    assert sel.levels_used == ["industry", "industry_group"]
    assert set(sel.candidates.index) == {"AUT1", "EUAUTO.DE", "PART1", "PART2"}


def test_manual_include_and_exclude():
    sel = run(include=["FOOD"], exclude=["AUT1"])
    c = sel.candidates
    assert "AUT1" not in c.index
    assert c.loc["FOOD", "manual"] and c.loc["FOOD", "match"] == "Manual"
    assert c.loc["FOOD", "pts_industry"] == 0
    assert sel.top(2).index[0] == "FOOD"              # manual peers always kept in the final list


def test_manual_include_without_data_warns():
    sel = run(include=["NOPE"])
    assert any("NOPE" in w for w in sel.warnings)


def test_unknown_target_raises():
    with pytest.raises(PeerSelectionError):
        select_peers("ZZZ", PeerConfig(), universe=make_universe(), provider=StubProvider(DATA),
                     fx_provider=StubFx())


def test_config_validation():
    with pytest.raises(ValueError):
        PeerConfig(size_band=(2.0, 4.0))
    with pytest.raises(ValueError):
        PeerConfig(region="Mars")


def test_live_name_dedupe():
    # Two tickers the provider reports as the same company (stale listing): keep one
    data = dict(DATA, AUT2=(50e9, 0.05, 0.15))
    provider = StubProvider(data)
    orig = provider.screen

    def screen(t, refresh=False):
        s = orig(t)
        if s and t in ("AUT1", "AUT2"):
            return ScreeningData(t, "Same Company AG", s.currency, s.market_cap, s.revenue_growth, s.ebitda_margin, "stub")
        return s

    provider.screen = screen
    sel = run(provider=provider)
    assert ("AUT1" in sel.candidates.index) != ("AUT2" in sel.candidates.index)
    assert any("duplicate" in w for w in sel.warnings)


# --- screening data flags -------------------------------------------------------------------------

def test_screening_flags_multi_class_and_extreme_growth():
    info = {"currency": "CHF", "marketCap": 93.7e9, "currentPrice": 86300.0, "sharesOutstanding": 133905,
            "revenueGrowth": 1.5, "ebitda": 1e9, "ebitdaMargins": 0.2, "longName": "Lindt"}
    s = screening_from_info("LISN.SW", info)
    assert any("multi-class" in f for f in s.flags)
    assert any("extreme revenue growth" in f for f in s.flags)


def test_screening_pence_and_bank_margin():
    info = {"currency": "GBp", "marketCap": 208e9, "currentPrice": 1218.4, "sharesOutstanding": 17.07e9,
            "ebitdaMargins": 0.0, "ebitda": None, "revenueGrowth": 0.06}
    s = screening_from_info("HSBA.L", info)
    assert s.currency == "GBP" and s.market_cap == 208e9
    assert s.ebitda_margin is None                 # 0.0 with no EBITDA = not meaningful
    assert s.flags == ()                           # 12.184 GBP x 17.07bn ~ 208bn: consistent


# --- curated peer sets (D-045) -----------------------------------------------------------------------

def test_curated_peers_ranked_first_marked_and_used_by_default():
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "Classified as an automaker but priced as luxury.", ("LUX1", "FOOD"))
    sel = run(curated=cur)
    c = sel.candidates
    assert set(c.index[:2]) == {"LUX1", "FOOD"}                        # curated first (by score within)
    assert c.loc["LUX1", "curated"] and c.loc["LUX1", "match"] == "Curated"
    assert not c.loc["AUT1", "curated"]                                 # automatic candidates still listed
    assert set(sel.top(10).index) == {"LUX1", "FOOD"}                   # default list = curated set only
    assert "curated" in c.loc["LUX1", "rationale"]
    assert any("Luxury peers" in w for w in sel.warnings)


def test_curated_peer_without_data_is_left_out_with_warning():
    from comps.reference import CuratedPeers

    sel = run(curated=CuratedPeers("TGT", "Set", "why", ("LUX1", "NOPE")))
    assert "NOPE" not in sel.candidates.index
    assert any("NOPE" in w for w in sel.warnings)


def test_manual_additions_kept_on_top_of_curated_set():
    from comps.reference import CuratedPeers

    sel = run(curated=CuratedPeers("TGT", "Set", "why", ("LUX1",)), include=["AUT2"])
    assert list(sel.top(10).index) == ["AUT2", "LUX1"]


def test_auto_selection_has_no_curated_rows():
    sel = run()
    assert not sel.candidates["curated"].any() and sel.curated is None
