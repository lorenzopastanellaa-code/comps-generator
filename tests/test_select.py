"""Peer scoring and selection (offline: stub provider, stub FX, synthetic universe)."""

import math
from datetime import date

import pandas as pd
import pytest

from comps.data.fetch import screening_from_info
from comps.data.fx import FxQuote
from comps.data.models import ScreeningData
import numpy as np

from comps.peers.embeddings import DescriptionIndex
from comps.peers.select import (
    PeerConfig,
    PeerSelectionError,
    ScoreWeights,
    business_closeness,
    gap_closeness,
    match_level,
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


def descriptions(vecs: dict[str, list[float]]) -> DescriptionIndex:
    """Tiny description index: 2-D 'business' vectors, normalised to unit length."""
    syms = list(vecs)
    v = np.array([vecs[s] for s in syms], dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    return DescriptionIndex(np.array(syms), v, "test", "2026-12-14")


# Axis 0 = "mass-market cars", axis 1 = "luxury goods". The target describes itself as a luxury carmaker.
DESC = descriptions({
    "TGT": [0.6, 0.8], "AUT1": [1, 0.05], "AUT2": [1, 0.1], "AUT3": [1, 0.0], "EUAUTO.DE": [1, 0.05],
    "HUGE": [1, 0.1], "TINY": [1, 0.1], "PART1": [1, -0.3], "PART2": [1, -0.4],
    "LUX1": [0.55, 0.83], "FOOD": [-0.5, 0.5],
})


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
    assert gap_closeness(float("nan"), 0.10, 0.20) is None


def test_business_closeness_rescales_per_target():
    assert business_closeness(0.9, 0.5, 0.9) == 1.0            # as close as the nearest neighbour
    assert business_closeness(0.7, 0.5, 0.9) == pytest.approx(0.5)
    assert business_closeness(0.3, 0.5, 0.9) == 0.0            # below the median company: nothing
    assert business_closeness(None, 0.5, 0.9) is None
    assert business_closeness(0.7, 0.9, 0.9) is None           # degenerate scale


def test_score_components_sum_to_100_for_perfect_match():
    s = score_candidate(1.0, "industry", 1.0, 0.1, 0.2, 0.1, 0.2, PeerConfig())
    assert s["score"] == pytest.approx(100)
    w = ScoreWeights()
    assert w.total == pytest.approx(100)
    assert s == {"pts_business": w.business, "pts_class": w.classification, "pts_margin": w.margin,
                 "pts_growth": w.growth, "pts_size": w.size, "score": pytest.approx(100)}


def test_score_classification_levels_and_missing_data():
    cfg = PeerConfig()
    c = cfg.weights.classification
    assert score_candidate(1, "industry_group", 1, 0.1, 0.2, 0.1, 0.2, cfg)["pts_class"] == pytest.approx(0.6 * c)
    assert score_candidate(1, "sector", 1, 0.1, 0.2, 0.1, 0.2, cfg)["pts_class"] == pytest.approx(0.3 * c)
    assert score_candidate(1, "adjacent", 1, 0.1, 0.2, 0.1, 0.2, cfg)["pts_class"] == 0
    s = score_candidate(None, "industry", 1, None, 0.2, 0.1, 0.2, cfg)
    assert s["pts_growth"] == 0 and s["pts_business"] == 0        # missing data never earns points
    assert s["score"] == pytest.approx(100 - cfg.weights.growth - cfg.weights.business)


def test_match_level_marks_adjacent_sectors():
    from comps.peers.select import TargetProfile

    t = TargetProfile("T", "T", "US", CD, AUTO_G, AUTOS, "t", None, 1.0)
    assert match_level({"sector": CD, "industry_group": AUTO_G, "industry": "Auto Parts"}, t) == "industry_group"
    assert match_level({"sector": "Consumer Staples", "industry_group": "x", "industry": "y"}, t) == "adjacent"
    assert match_level({"sector": "Utilities", "industry_group": "x", "industry": "y"}, t) is None


# --- stage 1 + 2 without descriptions (classification and financials only) ---------------------------

def test_without_descriptions_pool_is_classification_based():
    sel = run()
    c = sel.candidates
    assert {"AUT1", "AUT2", "AUT3", "EUAUTO.DE", "PART1", "PART2", "LUX1", "HUGE"} == set(c.index)
    assert "TGT" not in c.index                       # target never its own peer
    assert "FOOD" not in c.index                      # other sector: only reachable by description
    assert not sel.uses_descriptions
    assert any("unavailable" in w for w in sel.warnings)
    assert c.loc["AUT1", "route"] == "industry" and c.loc["PART1", "route"] == "industry group"
    assert c.loc["LUX1", "route"] == "sector"


def test_ranking_and_breakdown():
    sel = run()
    c = sel.candidates
    w = sel.config.weights
    assert c.index[0] == "AUT1"                       # identical twin (no description) ranks first
    assert c.loc["AUT1", "score"] == pytest.approx(100 - w.business)
    assert c.loc["AUT3", "pts_growth"] == 0           # missing growth earns nothing
    assert c.loc["AUT3", "pts_size"] == pytest.approx(w.size * (1 - math.log(2) / math.log(10)))
    assert list(c["score"]) == sorted(c["score"], reverse=True)
    assert "same industry" in c.loc["AUT1", "rationale"]
    steps = [f["step"] for f in sel.funnel]
    assert steps[:3] == ["Universe", "Region and size pre-filter", "Candidate pool"]
    assert "In size band" in steps


def test_fx_applied_before_size_comparison():
    sel = run()
    assert sel.candidates.loc["EUAUTO.DE", "market_cap_usd"] == pytest.approx(110e9)
    assert sel.candidates.loc["EUAUTO.DE", "size_x"] == pytest.approx(1.1)


def test_bucket_prefilter_avoids_screening_tiny_companies():
    provider = StubProvider(DATA)
    run(provider=provider)
    assert "TINY" not in provider.calls


def test_region_filter():
    sel = run(config=PeerConfig(min_peers=1, region="Europe"))
    assert list(sel.candidates.index) == ["EUAUTO.DE"]


def test_custom_size_band():
    sel = run(config=PeerConfig(min_peers=2, size_band=(0.8, 1.25)))
    assert set(sel.candidates.index) == {"AUT1", "EUAUTO.DE", "PART1", "PART2", "LUX1"}   # AUT2 0.5x, AUT3 2x out
    sel = run(config=PeerConfig(min_peers=10, size_band=(0.8, 1.25)))
    assert any(w.startswith("Only 5 candidates passed") for w in sel.warnings)


def test_pool_cap_limits_market_data_calls():
    provider = StubProvider(DATA)
    sel = run(provider=provider, config=PeerConfig(max_screen=3))
    assert len(sel.pool.symbols) == 3
    assert len([c for c in provider.calls if c != "TGT"]) == 3
    assert sel.pool.symbols[:2] == ["AUT1", "AUT2"] or set(sel.pool.symbols) <= {"AUT1", "AUT2", "AUT3", "EUAUTO.DE"}
    assert any(f["step"] == "Screened (cap)" for f in sel.funnel)


# --- with business descriptions --------------------------------------------------------------------

def test_descriptions_pull_in_the_business_model_peer():
    sel = run(descriptions=DESC)
    c = sel.candidates
    assert sel.uses_descriptions
    assert c.index[0] == "LUX1"                       # luxury-goods description outweighs the industry label
    assert c.loc["LUX1", "pts_business"] == pytest.approx(sel.config.weights.business)
    assert "description" in c.loc["LUX1", "route"]
    assert c.loc["AUT1", "pts_business"] < c.loc["LUX1", "pts_business"]
    assert "business description" in c.loc["LUX1", "rationale"]


def test_adjacent_sector_reachable_by_description():
    sel = run(descriptions=DESC)
    c = sel.candidates
    assert "FOOD" in c.index                          # Consumer Staples is adjacent to Consumer Discretionary
    assert c.loc["FOOD", "match"] == "Adjacent sector" and c.loc["FOOD", "pts_class"] == 0


def test_peer_of_peer_route_is_recorded():
    sel = run(descriptions=DESC, config=PeerConfig(pool_description=1, pool_seeds=1, pool_seed_neighbours=2))
    routes = sel.pool.routes
    assert routes["LUX1"][0] == "description"
    assert any("peer-of-peer" in r for r in routes.values())


def test_target_without_description_falls_back_with_warning():
    sel = run(descriptions=descriptions({"AUT1": [1, 0], "AUT2": [1, 0.1]}))
    assert not sel.uses_descriptions
    assert any("no business description" in w for w in sel.warnings)


# --- manual overrides ------------------------------------------------------------------------------

def test_manual_include_and_exclude():
    sel = run(include=["FOOD"], exclude=["AUT1"])
    c = sel.candidates
    assert "AUT1" not in c.index
    assert c.loc["FOOD", "manual"] and c.loc["FOOD", "match"] == "Manually added"
    assert c.loc["FOOD", "rationale"].startswith("manually added")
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

def test_screening_flags_share_classes_and_extreme_growth():
    # Lindt: registered shares + participation certificates. The provider's market cap covers both.
    info = {"currency": "CHF", "marketCap": 23.3e9, "currentPrice": 86300.0, "sharesOutstanding": 133905,
            "impliedSharesOutstanding": 270000, "revenueGrowth": 1.5, "ebitda": 1e9, "ebitdaMargins": 0.2,
            "longName": "Lindt"}
    s = screening_from_info("LISN.SW", info)
    assert any("covers all share classes" in f for f in s.flags)
    assert s.market_cap == pytest.approx(86300.0 * 270000) and not s.size_unreliable
    assert any("extreme revenue growth" in f for f in s.flags)


@pytest.mark.parametrize("provider, price, listed, total, expected, flag, unreliable", [
    (1000.0, 10.0, 100.0, None, 1000.0, None, False),             # consistent: provider figure, no flag
    (1200.0, 10.0, 100.0, 100.0, 1200.0, None, False),            # within 25%: no flag
    (10340.0, 10.0, 100.0, 1034.0, 10340.0, "all share classes", False),   # tracking stock: 10.3x, explained
    (1290.0, 10.0, 100.0, 129.0, 1290.0, "all share classes", False),      # preferred shares: 1.3x, explained
    (1500.0, 10.0, 100.0, 100.0, 1000.0, "price x shares used", False),    # 1.5x unexplained: our own figure
    (1500.0, 10.0, 100.0, None, 1000.0, "price x shares used", False),
    (5000.0, 10.0, 100.0, 120.0, 5000.0, "not reliable", True),            # 5x unexplained: not scored
    (300.0, 10.0, 100.0, None, 300.0, "not reliable", True),               # 0.3x unexplained
    (1000.0, None, 100.0, None, 1000.0, None, False),             # nothing to check against
    (None, 10.0, 100.0, None, None, None, False),
])
def test_reconcile_market_cap(provider, price, listed, total, expected, flag, unreliable):
    from comps.data.fetch import reconcile_market_cap

    mcap, note, bad = reconcile_market_cap(provider, price, listed, total)
    assert mcap == (pytest.approx(expected) if expected is not None else None)
    assert (flag in note) if flag else note is None
    assert bad is unreliable


def test_unreliable_market_cap_is_listed_but_not_scored():
    provider = StubProvider(DATA)
    orig = provider.screen

    def screen(t, refresh=False):
        s = orig(t)
        if s and t == "AUT1":
            return ScreeningData(t, t, s.currency, s.market_cap, s.revenue_growth, s.ebitda_margin, "stub",
                                 ("market cap not reliable: provider figure is 5.0x price x shares",), True)
        return s

    provider.screen = screen
    sel = run(provider=provider, descriptions=DESC)
    assert "AUT1" not in sel.candidates.index and sel.unreliable == ("AUT1",)
    step = next(f for f in sel.funnel if f["step"] == "Market cap reliable")
    assert "AUT1" in step["detail"]
    assert any("not reliable" in w and "AUT1" in w for w in sel.warnings)
    # an explicit manual addition is still honoured, with its flag visible
    sel = run(provider=provider, descriptions=DESC, include=["AUT1"])
    assert sel.candidates.loc["AUT1", "manual"] and "not reliable" in sel.candidates.loc["AUT1", "flags"]


# --- absolute size floor for the largest companies (D-055) -------------------------------------------

MEGA = dict(DATA, TGT=(3000e9, 0.10, 0.20), HUGE=(1000e9, 0.10, 0.20))


def mega_universe() -> Universe:
    rows = {
        "TGT": row("Target Motors", CD, AUTO_G, AUTOS, "United States", cap="Mega Cap"),
        "HUGE": row("Huge Auto", CD, AUTO_G, AUTOS, "United States", cap="Mega Cap"),
        "AUT1": row("Auto One", CD, AUTO_G, AUTOS, "United States"),
        "AUT2": row("Auto Two", CD, AUTO_G, AUTOS, "United States"),
        "PART1": row("Parts One", CD, AUTO_G, "Auto Parts", "United States"),
        "TINY": row("Tiny Auto", CD, AUTO_G, AUTOS, "United States", cap="Mid Cap"),
    }
    return Universe.from_raw(pd.DataFrame.from_dict(rows, orient="index", columns=COLS))


def run_mega(**kw):
    cfg = kw.pop("config", PeerConfig(min_peers=3))
    data = dict(MEGA, TINY=(20e9, 0.10, 0.20))
    return select_peers("TGT", cfg, universe=mega_universe(), provider=StubProvider(data), fx_provider=StubFx(),
                        as_of=date(2026, 12, 11), **kw)


def test_size_floor_gives_mega_caps_a_peer_pool():
    sel = run_mega()
    # 0.1x of $3tn is $300bn: only HUGE would pass. The $50bn floor lets the $50bn-$300bn companies in.
    assert set(sel.candidates.index) == {"HUGE", "AUT1", "AUT2", "PART1"}        # TINY ($20bn) stays out
    assert sel.size_floor_applied and sel.band_usd == (50e9, 30000e9)
    assert sel.band_x[0] == pytest.approx(50 / 3000)
    step = next(f for f in sel.funnel if f["step"] == "In size band")
    assert "size floor applied: lower edge $50bn instead of $300bn" in step["detail"]
    assert "size floor applied" in sel.size_floor_note


def test_size_points_use_the_applied_band():
    c = run_mega().candidates
    # 0 at the applied lower edge ($50bn), more for the larger companies inside the widened zone
    assert c.loc["AUT2", "pts_size"] == pytest.approx(0.0, abs=1e-6)             # exactly $50bn
    assert 0 < c.loc["PART1", "pts_size"] < c.loc["AUT1", "pts_size"] < c.loc["HUGE", "pts_size"]
    expected = 21 * (1 - math.log(3000 / 100) / math.log(3000 / 50))
    assert c.loc["AUT1", "pts_size"] == pytest.approx(expected)


def test_no_size_floor_below_the_threshold_or_with_a_tighter_band():
    sel = run()                                                 # $100bn target: 0.1x = $10bn, under the floor
    assert not sel.size_floor_applied and sel.size_floor_note == ""
    assert sel.band_usd == (10e9, 1000e9)
    sel = run_mega(config=PeerConfig(min_peers=3, size_band=(0.25, 4.0)))        # the user tightened the band
    assert not sel.size_floor_applied and set(sel.candidates.index) == {"HUGE"}
    sel = run_mega(config=PeerConfig(min_peers=3, size_floor_usd=250e9))         # the floor is a setting
    assert set(sel.candidates.index) == {"HUGE"} and sel.band_usd[0] == 250e9


def test_screening_pence_and_bank_margin():
    info = {"currency": "GBp", "marketCap": 208e9, "currentPrice": 1218.4, "sharesOutstanding": 17.07e9,
            "ebitdaMargins": 0.0, "ebitda": None, "revenueGrowth": 0.06}
    s = screening_from_info("HSBA.L", info)
    assert s.currency == "GBP" and s.market_cap == 208e9
    assert s.ebitda_margin is None                 # 0.0 with no EBITDA = not meaningful
    assert s.flags == ()                           # 12.184 GBP x 17.07bn ~ 208bn: consistent


# --- curated peer sets (D-045): only when explicitly requested ---------------------------------------

def test_curated_peers_ranked_first_and_marked():
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "Classified as an automaker but priced as luxury.", ("LUX1", "FOOD"))
    sel = run(curated=cur)
    c = sel.candidates
    assert set(c.index[:2]) == {"LUX1", "FOOD"}
    assert c.loc["LUX1", "curated"] and c.loc["LUX1", "match"] == "Curated"
    assert not c.loc["AUT1", "curated"]                                 # automatic candidates still listed
    assert set(sel.top(10).index) == {"LUX1", "FOOD"}                   # list = the requested curated set
    assert "curated" in c.loc["LUX1", "rationale"]
    assert any("Luxury peers" in w and "by hand" in w for w in sel.warnings)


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


# --- same company, different legal form (live-name dedupe) ----------------------------------------------

def _dedupe(names: dict[str, tuple[str, str, float]], target_name: str | None = None):
    """names: ticker -> (live name, country, market cap). Returns (kept tickers, dropped notes)."""
    from comps.peers.select import _company_key, _dedupe_live

    passing = {t: (ScreeningData(t, n, "USD", cap, None, None, "stub"), cap) for t, (n, c, cap) in names.items()}
    companies = pd.DataFrame({"country": [c for _, c, _ in names.values()]}, index=list(names))
    key = _company_key(target_name, "Canada") if target_name else None
    kept, dropped = _dedupe_live(passing, companies, key)
    return set(kept), dropped


def test_same_company_inc_and_limited_partnership_is_one_company():
    kept, dropped = _dedupe({
        "QSR.TO": ("Restaurant Brands International Inc.", "Canada", 30e9),
        "QSP-UN.TO": ("Restaurant Brands International Limited Partnership", "Canada", 28e9),
    })
    assert kept == {"QSR.TO"}                                  # the larger line stays
    assert dropped == ["QSP-UN.TO (= QSR.TO)"]
    kept, _ = _dedupe({"A": ("Acme Holdings L.P.", "United States", 5e9), "B": ("Acme Corporation", "United States", 9e9)})
    assert kept == {"B"}


def test_subsidiary_and_parent_stay_separate_companies():
    pairs = [("Hyundai Motor Company", "Hyundai Motor India Limited"),
             ("LG Electronics Inc.", "LG Electronics India Limited"),
             ("Siemens Energy AG", "Siemens Energy India Limited"), ("Nestlé S.A.", "Nestlé India Limited"),
             ("Alpha Bank S.A.", "Alpha Insurance Group")]            # shared first word only
    for parent, child in pairs:
        kept, dropped = _dedupe({"P": (parent, "India", 80e9), "C": (child, "India", 20e9)})
        assert kept == {"P", "C"} and dropped == []


def test_same_name_in_different_countries_is_not_merged():
    kept, _ = _dedupe({"A": ("Acme Inc.", "Canada", 1e9), "B": ("Acme Limited Partnership", "United States", 2e9)})
    assert kept == {"A", "B"}


def test_other_line_of_the_target_company_is_dropped():
    kept, dropped = _dedupe({"X": ("Restaurant Brands International Limited Partnership", "Canada", 28e9),
                             "Y": ("Other Co", "Canada", 5e9)}, target_name="Restaurant Brands International Inc.")
    assert kept == {"Y"} and dropped == ["X (= the target company)"]


def test_duplicate_legal_form_lines_reported_in_selection_warning():
    provider = StubProvider(dict(DATA))
    orig = provider.screen

    def screen(t, refresh=False):
        s = orig(t)
        names = {"AUT1": "Auto One Inc.", "AUT2": "Auto One Limited Partnership"}
        return ScreeningData(t, names[t], s.currency, s.market_cap, s.revenue_growth, s.ebitda_margin, "stub") \
            if s and t in names else s

    provider.screen = screen
    sel = run(provider=provider)
    assert "AUT1" in sel.candidates.index and "AUT2" not in sel.candidates.index      # AUT1 is the larger line
    assert any("duplicate" in w and "AUT2 (= AUT1)" in w for w in sel.warnings)


# --- explicit exclusions and the target itself --------------------------------------------------------

def test_exclude_beats_curated_peer_set():
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "why", ("LUX1", "FOOD"))
    sel = run(curated=cur, exclude=["LUX1"])
    assert "LUX1" not in sel.candidates.index and "FOOD" in sel.candidates.index
    assert "LUX1" not in sel.top(10).index
    assert any("LUX1" in w and "excluded" in w for w in sel.warnings)


def test_target_cannot_be_added_as_its_own_manual_peer():
    sel = run(include=["TGT", "AUT2"])
    assert "TGT" not in sel.candidates.index
    assert sel.candidates.loc["AUT2", "manual"]                          # other manual peers still work
    assert any("TGT" in w and "target" in w for w in sel.warnings)


# --- adaptive size floor (experiment, size_min_candidates; default 0 = fixed floor) ---------------------

def _mega_cfg(n, **kw):
    return PeerConfig(min_peers=kw.pop("min_peers", 3), size_min_candidates=n, **kw)


def test_adaptive_floor_off_is_identical_to_the_fixed_floor():
    a, b = run_mega(), run_mega(config=_mega_cfg(0))
    pd.testing.assert_frame_equal(a.candidates, b.candidates)
    assert a.funnel == b.funnel and a.band_usd == b.band_usd and a.size_edge_mode == "fixed"
    assert PeerConfig().size_min_candidates == 0
    with pytest.raises(ValueError):
        PeerConfig(size_min_candidates=-1)


def test_adaptive_floor_lowers_the_edge_only_until_n_candidates_pass():
    # caps at or above $50bn: HUGE 1000, AUT1 100, PART1 80, AUT2 50. 0.1x of $3tn = $300bn (1 passes)
    sel = run_mega(config=_mega_cfg(2, min_peers=2))
    assert set(sel.candidates.index) == {"HUGE", "AUT1"}              # the 2nd largest sets the edge: $100bn
    assert sel.band_usd == (100e9, 30000e9) and sel.size_floor_applied and sel.size_edge_mode == "adaptive"
    assert sel.band_x[0] == pytest.approx(100 / 3000)
    step = next(f for f in sel.funnel if f["step"] == "In size band")
    assert step["count"] == 2
    assert ("size floor applied: lower edge lowered from 0.1x ($300bn) to $100bn, the level at which 2 "
            "candidates pass (never below $50bn)") in step["detail"]
    assert sel.size_floor_note.startswith("size floor applied: lower edge lowered from 0.1x")
    assert sel.candidates.loc["AUT1", "pts_size"] == pytest.approx(0.0, abs=1e-6)     # 0 at the new edge
    assert sel.candidates.loc["HUGE", "pts_size"] > 0
    assert not any("Only" in w for w in sel.warnings)

    sel = run_mega(config=_mega_cfg(3))
    assert set(sel.candidates.index) == {"HUGE", "AUT1", "PART1"} and sel.band_usd[0] == 80e9


def test_adaptive_floor_stops_at_the_floor_when_fewer_than_n_pass():
    sel = run_mega(config=_mega_cfg(10, min_peers=10))
    assert set(sel.candidates.index) == {"HUGE", "AUT1", "AUT2", "PART1"}      # same as the fixed floor
    assert sel.band_usd[0] == 50e9 and sel.size_floor_applied and sel.size_edge_mode == "limit"
    assert "lower edge $50bn (limit); only 4 candidates pass" in sel.size_floor_note
    assert any(w.startswith("Only 4 candidates passed") for w in sel.warnings)       # the usual few-peers warning


def test_adaptive_floor_leaves_a_band_alone_when_one_tenth_already_has_n():
    sel = run_mega(config=_mega_cfg(1))                 # 0.1x ($300bn) already leaves 1 candidate (HUGE)
    assert set(sel.candidates.index) == {"HUGE"} and sel.band_usd[0] == pytest.approx(300e9)
    assert not sel.size_floor_applied and sel.size_floor_note == ""
    plain = run()                                       # a $100bn target never needed the floor
    on = run(config=PeerConfig(min_peers=3, size_min_candidates=20))
    pd.testing.assert_frame_equal(plain.candidates, on.candidates)
    assert on.band_usd == plain.band_usd and not on.size_floor_applied


# =============================================================================================
# Ownership check (D-065) and progress messages
# =============================================================================================

def own_universe() -> Universe:
    car = (CD, AUTO_G, AUTOS)
    rows = {
        "TGT": row("Target Motors", *car, "United States"),
        "SUB": row("Target Motors India", *car, "India"),            # a locally listed subsidiary of the target
        "A1": row("Auto One", *car, "United States"),
        "A2": row("Auto Two", *car, "United States"),
        "A3": row("Auto Three", *car, "United States"),
        "HOLD": row("Holding Autos", *car, "France"),                # holding of OPCO (same revenue, smaller)
        "OPCO": row("Operating Autos", *car, "France"),
        "HOLD2": row("Family Vehicle Autos", *car, "Italy"),         # closely held; its operating company
        "OPCO2": row("Lux Operating Autos", *car, "Italy"),          # is not in the pool
        "BIG": row("Big Autos", *car, "Japan"),
    }
    return Universe.from_raw(pd.DataFrame.from_dict(rows, orient="index", columns=COLS))


def own_data(**extra):
    """Screening data with the ownership fields; `extra` = ticker -> field changes."""
    names = own_universe().companies["name"].to_dict()
    base = {
        "TGT": dict(market_cap=100e9),
        "SUB": dict(market_cap=60e9, insiders_held=0.70, parent_name="Target Motors Limited"),
        "A1": dict(market_cap=90e9), "A2": dict(market_cap=80e9), "A3": dict(market_cap=120e9),
        "HOLD": dict(market_cap=30e9, revenue=5e9, financial_currency="USD"),
        "OPCO": dict(market_cap=90e9, revenue=5e9, financial_currency="USD"),
        "HOLD2": dict(market_cap=40e9, revenue=7e9, financial_currency="USD", insiders_held=0.60),
        "OPCO2": dict(market_cap=110e9, revenue=7e9, financial_currency="USD"),
        "BIG": dict(market_cap=70e9, revenue=3e9, financial_currency="USD"),
    }
    for k, v in extra.items():
        base[k] = {**base[k], **v}
    return {s: ScreeningData(s, names[s], "USD", d["market_cap"], 0.10, 0.20, "stub",
                             **{k: v for k, v in d.items() if k != "market_cap"}) for s, d in base.items()}


class OwnProvider:
    name = "stub"

    def __init__(self, data):
        self.data, self.calls = data, []

    def screen(self, ticker, refresh=False):
        self.calls.append(ticker)
        return self.data.get(ticker)

    def fetch(self, ticker, refresh=False):
        raise NotImplementedError


def run_own(data=None, **kw):
    provider = kw.pop("provider", OwnProvider(data or own_data()))
    cfg = kw.pop("config", PeerConfig(min_peers=1))
    sel = select_peers("TGT", cfg, universe=own_universe(), provider=provider, fx_provider=StubFx(),
                       as_of=date(2026, 12, 11), **kw)
    return sel, provider


def test_listed_subsidiary_of_the_target_is_dropped_from_the_automatic_list():
    sel, _ = run_own()
    assert "SUB" not in sel.candidates.index
    assert {"A1", "A2", "A3", "BIG"} <= set(sel.candidates.index)
    step = next(f for f in sel.funnel if f["step"] == "After ownership check")
    assert "SUB (listed subsidiary of the target" in step["detail"]
    assert step["count"] == len(sel.candidates)
    assert any(w.startswith("Left out because they are not independent companies") and "SUB" in w
               for w in sel.warnings)
    assert sel.related == {}                      # dropped companies are not "related peers": only kept ones are


def test_the_same_subsidiary_added_by_hand_is_kept_flagged_and_recorded():
    sel, _ = run_own(include=["SUB"])
    assert "SUB" in sel.candidates.index
    assert "not independent of the target" in sel.candidates.loc["SUB", "flags"]
    assert "listed subsidiary of the target" in sel.related["SUB"]
    assert sel.candidates.loc["SUB", "manual"]
    # the automatic pass still says it left the company out
    assert any(w.startswith("Left out because they are not independent companies") for w in sel.warnings)


def test_a_manual_peer_with_no_ownership_link_is_not_recorded_as_related():
    sel, _ = run_own(include=["BIG"])
    assert sel.related == {} and "not independent" not in sel.candidates.loc["BIG", "flags"]


def test_holding_company_is_dropped_in_favour_of_its_operating_company():
    sel, _ = run_own()
    assert "HOLD" not in sel.candidates.index and "OPCO" in sel.candidates.index
    detail = next(f for f in sel.funnel if f["step"] == "After ownership check")["detail"]
    assert "HOLD (holding company of OPCO" in detail


def test_named_parent_without_revenue_is_dropped_as_a_holding_company():
    # A1 names "Big Autos" as its parent and Big Autos reports no revenue of its own: it only holds the stake
    # (the holding books it at equity, so the same-revenue rule cannot see the pair).
    sel, _ = run_own(own_data(A1=dict(parent_name="Big Autos SE", revenue=9e9, financial_currency="USD"),
                              BIG=dict(revenue=None)))
    assert "BIG" not in sel.candidates.index and "A1" in sel.candidates.index
    detail = next(f for f in sel.funnel if f["step"] == "After ownership check")["detail"]
    assert "BIG (holding company of A1" in detail and "no revenue of its own" in detail


def test_named_parent_that_consolidates_the_subsidiary_is_kept():
    # Same link, but the parent's revenue is larger than the subsidiary's: an operating parent. Both stay
    # in the candidate list; flagging the pair is the comparability check's job.
    sel, _ = run_own(own_data(A1=dict(parent_name="Big Autos SE", revenue=2e9, financial_currency="USD")))
    assert {"BIG", "A1"} <= set(sel.candidates.index)


def test_ordinary_unrelated_candidates_are_never_dropped():
    data = own_data()
    for s in ("SUB", "HOLD", "HOLD2"):
        data.pop(s)
    sel, _ = run_own(data)
    assert not any(f["step"] == "After ownership check" for f in sel.funnel)
    assert not any("not independent" in w for w in sel.warnings)
    assert sel.related == {}
    assert {"A1", "A2", "A3", "OPCO", "OPCO2", "BIG"} == set(sel.candidates.index)


def test_closely_held_top_candidate_is_dropped_when_an_unscreened_company_reports_the_same_revenue():
    # OPCO2 is excluded from the pool, so only the second pass can find it (same country, same industry).
    sel, provider = run_own(exclude=["OPCO2"])
    assert "OPCO2" in provider.calls                           # looked up by the second pass
    assert "HOLD2" not in sel.candidates.index
    detail = next(f for f in sel.funnel if f["step"] == "After ownership check")["detail"]
    assert "HOLD2 (holding company of OPCO2" in detail


def test_second_pass_keeps_the_candidate_when_the_other_company_is_not_larger():
    data = own_data(OPCO2=dict(market_cap=35e9))                # smaller than HOLD2 (40bn): HOLD2 is the bigger
    sel, provider = run_own(data, exclude=["OPCO2"])
    assert "OPCO2" in provider.calls and "HOLD2" in sel.candidates.index


def test_second_pass_only_looks_at_closely_held_candidates():
    data = own_data(HOLD2=dict(insiders_held=0.30))             # below the 50% line: no extra look-up
    sel, provider = run_own(data, exclude=["OPCO2"])
    assert "OPCO2" not in provider.calls and "HOLD2" in sel.candidates.index


def test_second_pass_needs_the_same_revenue():
    data = own_data(OPCO2=dict(revenue=7.5e9))
    sel, _ = run_own(data, exclude=["OPCO2"])
    assert "HOLD2" in sel.candidates.index


# --- progress messages ---------------------------------------------------------------------------------

def test_progress_reports_the_stages_in_order():
    lines = []
    run_own(progress=lines.append)
    assert lines[0] == "Reading the profile of TGT…"
    stage = lambda prefix: next(i for i, x in enumerate(lines) if x.startswith(prefix))   # noqa: E731
    assert stage("Reading the profile") < stage("Searching") < stage("Reading market data") < stage("Scoring")
    assert lines[stage("Searching")].endswith("companies in the size band and region…")
    market = [x for x in lines if x.startswith("Reading market data")]
    n = int(market[-1].split("/")[1].rstrip("…").replace(",", ""))
    assert market[-1] == f"Reading market data {n:,}/{n:,}…"       # the last line is n/n
    assert lines[-1].startswith("Scoring") and lines[-1].endswith("candidates…")


def test_progress_is_called_from_the_calling_thread():
    import threading

    threads = set()
    run_own(progress=lambda _t: threads.add(threading.get_ident()))
    assert threads == {threading.get_ident()}


def test_passing_no_progress_callback_changes_nothing():
    quiet, _ = run_own()
    loud, _ = run_own(progress=lambda _t: None)
    pd.testing.assert_frame_equal(quiet.candidates, loud.candidates)
    assert quiet.funnel == loud.funnel and quiet.warnings == loud.warnings and quiet.related == loud.related
