"""Comparability check: levels, reasons, thresholds, missing data (synthetic data, no network).

Base company (tests.conftest.make_company): market cap 1,000, EV 1,250, revenue 1,250, EBITDA 250
(20% margin), NTM revenue +10%, NTM net income 100. Its multiples: EV/EBITDA 5.0x, EV/Revenue 1.0x,
P/E NTM 10.0x. Changing only the market cap m moves the multiples together:
EV/EBITDA = EV/Revenue = (m + 250) / 1250 x the base value, P/E = m / 1000 x the base value.
"""

import dataclasses
import math

import numpy as np
import pandas as pd
import pytest

from comps.calc.comparability import (
    CAUTION, OK, POOR, ComparabilityCheck, ComparabilityConfig, Finding, assess_comps, assess_screen,
)
from comps.calc.multiples import build_comps
from tests.conftest import make_company



def peers(n=4, **kw):
    return [make_company(f"P{i}", **kw) for i in range(n)]


def target(market_cap=1000.0, **kw):
    return make_company("TGT", market_cap=market_cap, price=market_cap / 100, **kw)


def comps(t=None, p=None):
    return build_comps(p if p is not None else peers(), t if t is not None else target())


def keys(check):
    return {f.key for f in check.findings}


def finding(check, key):
    return next(f for f in check.findings if f.key == key)


# =============================================================================================
# Clear cases
# =============================================================================================

def test_identical_peers_are_ok():
    c = assess_comps(comps())
    assert c.level == OK and not c.triggered
    assert c.reasons == ()
    assert {"valuation", "margin", "growth"} <= keys(c)
    assert c.message() == c.headline
    assert "comparable" in c.headline


def test_premium_alone_is_caution_not_poor():
    # Trades at 2.5x the peers on every multiple, with the same margin and growth.
    c = assess_comps(comps(target(2875.0)))   # EV ratio 2.5, P/E ratio 2.875
    assert c.level == CAUTION and c.triggered
    assert {f.key for f in c.reasons} == {"valuation", "implied_price"}   # both are the valuation side
    assert "premium" in c.headline            # says it may be deserved
    assert finding(c, "margin").severity == OK and finding(c, "growth").severity == OK


def test_extreme_valuation_alone_is_poor():
    c = assess_comps(comps(target(5000.0)))   # about 4x the peers on every multiple
    assert c.level == POOR
    assert finding(c, "valuation").severity == POOR
    assert "very different multiple" in c.headline


def test_fundamentals_alone_is_caution():
    # Margin 40% vs 20% at an unchanged EV: EV/EBITDA halves, but EV/Revenue and P/E are unchanged,
    # so the median valuation gap is zero and only the fundamentals gap is reported.
    c = assess_comps(comps(target(ebitda_ltm=500.0)))
    assert c.level == CAUTION
    assert [f.key for f in c.reasons] == ["margin"]
    assert finding(c, "valuation").severity == OK
    assert finding(c, "margin").text == "EBITDA margin 40% vs peer median 20%: 20 points higher"


def test_fundamentals_plus_valuation_is_poor():
    c = assess_comps(comps(target(2875.0, ebitda_ltm=500.0)))
    assert c.level == POOR
    assert {"valuation", "margin"} <= {f.key for f in c.reasons}
    assert "poor fit" in c.headline
    assert "profitability or growth" in c.headline


def test_growth_alone_is_caution_and_both_fundamentals_without_valuation_stay_caution():
    c = assess_comps(comps(target(revenue_ntm=1250.0 * 1.4)))   # +40% vs +10%
    assert c.level == CAUTION and [f.key for f in c.reasons] == ["growth"]
    c2 = assess_comps(comps(target(ebitda_ltm=500.0, revenue_ntm=1250.0 * 1.4)))
    assert c2.level == CAUTION and {f.key for f in c2.reasons} == {"margin", "growth"}


def test_discount_is_described_as_a_discount():
    c = assess_comps(comps(target(100.0)))          # EV 350 vs 1,250: about 0.28x
    f = finding(c, "valuation")
    assert f.gap < 0 and "x the peer median (a discount)" in f.text and "0.3x" in f.text
    assert c.triggered


# =============================================================================================
# Thresholds (boundary: a gap exactly at the threshold counts as flagged)
# =============================================================================================

def test_margin_threshold_boundary():
    at = assess_comps(comps(target(ebitda_ltm=1250.0 * 0.35, d_and_a_ltm=0.0)))   # 35% vs 20%: 15 points
    below = assess_comps(comps(target(ebitda_ltm=1250.0 * 0.349)))
    assert finding(at, "margin").severity == CAUTION
    assert finding(below, "margin").severity == OK
    assert finding(at, "margin").gap == pytest.approx(15.0)


def test_growth_threshold_boundary():
    at = assess_comps(comps(target(revenue_ntm=1250.0 * 1.30)))     # 30% vs 10%: 20 points
    below = assess_comps(comps(target(revenue_ntm=1250.0 * 1.299)))
    assert finding(at, "growth").severity == CAUTION
    assert finding(below, "growth").severity == OK


def test_valuation_threshold_boundary():
    at = assess_comps(comps(target(2250.0)))            # EV/EBITDA and EV/Revenue exactly 2.0x
    below = assess_comps(comps(target(2200.0)))
    assert finding(at, "valuation").severity == CAUTION
    assert finding(at, "valuation").gap == pytest.approx(math.log(2.0))
    assert finding(below, "valuation").severity == OK


def test_extreme_valuation_boundary():
    at = assess_comps(comps(target(3500.0)))            # exactly 3.0x on EV multiples
    below = assess_comps(comps(target(3400.0)))
    assert finding(at, "valuation").severity == POOR
    assert finding(below, "valuation").severity == CAUTION


def test_implied_price_finding_is_folded_in_and_matches_the_d046_check():
    c = assess_comps(comps(target(2875.0)))
    f = finding(c, "implied_price")
    assert f.severity != OK and f.gap < -0.5
    assert "below the market" in f.text
    # one banner: the implied-price finding sits next to the valuation finding in the same check
    assert c.level == CAUTION and {"valuation", "implied_price"} <= {x.key for x in c.reasons}


@pytest.mark.parametrize("market_cap", [300.0, 600.0, 900.0, 1000.0, 1500.0, 2200.0, 2875.0, 5000.0])
def test_implied_price_flag_is_exactly_the_sanity_check(market_cap):
    r = comps(target(market_cap))
    f = finding(assess_comps(r), "implied_price")
    assert (f.severity != OK) == r.sanity.triggered
    assert f.gap == pytest.approx(r.sanity.gap)


def test_implied_price_follows_the_editable_sanity_threshold():
    from comps.calc.multiples import CompsConfig
    r = build_comps(peers(), target(600.0), CompsConfig(sanity_threshold=0.50))   # implied about +67%
    assert finding(assess_comps(r), "implied_price").severity == CAUTION           # upside above 50% flags
    r2 = build_comps(peers(), target(600.0), CompsConfig(sanity_threshold=0.90))
    assert finding(assess_comps(r2), "implied_price").severity == OK


def test_implied_price_extreme_only_at_three_times_away():
    assert finding(assess_comps(comps(target(2875.0))), "implied_price").severity == CAUTION   # about 2x away
    assert finding(assess_comps(comps(target(5000.0))), "implied_price").severity == POOR      # >3x below


def test_implied_price_alone_can_trigger_caution():
    # Headline multiples removed from the stats so only the implied-price gap speaks.
    r = comps(target(2875.0))
    r = dataclasses.replace(r, stats={**r.stats, **{k: dataclasses.replace(r.stats[k], n=0, median=None)
                                                    for k in ("ev_ebitda_ltm", "ev_revenue_ltm", "pe_ntm")}})
    c = assess_comps(r)
    assert "valuation" not in keys(c)
    assert c.level == CAUTION and [f.key for f in c.reasons] == ["implied_price"]


def test_custom_thresholds_are_respected():
    cfg = ComparabilityConfig(margin_gap_pts=5.0)
    c = assess_comps(comps(target(ebitda_ltm=1250.0 * 0.26)), cfg)   # 6 points
    assert finding(c, "margin").severity == CAUTION


# =============================================================================================
# Missing data, NM multiples, negative margin
# =============================================================================================

def test_bank_without_ebitda_has_no_margin_finding_but_is_still_judged():
    bank = target(ebitda_ltm=None, ebit_ltm=None)
    c = assess_comps(comps(bank, peers(ebitda_ltm=None, ebit_ltm=None)))
    assert "margin" not in keys(c)
    assert any("EBITDA margin" in u for u in c.unmeasured)
    assert any("EV/EBITDA" in u for u in c.unmeasured)
    assert {"valuation", "growth"} <= keys(c)
    assert c.level == OK                         # two lines (valuation, growth) were measured and fine


def test_too_little_evidence_is_caution_and_says_so():
    t = target(ebitda_ltm=None, revenue_ntm=None, net_income_ntm=None, eps_ntm=None)
    c = assess_comps(comps(t))
    assert c.level == CAUTION
    ev = finding(c, "evidence")
    assert "too little evidence" in ev.text
    assert "Too little data" in c.headline
    assert c.unmeasured


def test_nm_target_multiple_falls_back_on_the_others():
    t = target(net_income_ntm=-50.0)             # P/E NTM NM
    c = assess_comps(comps(t))
    f = finding(c, "valuation")
    assert "Median of 2 multiples" in f.text and "in line with" in f.text
    assert any("P/E NTM" in u for u in c.unmeasured)


def test_multiple_with_too_few_peers_is_left_out():
    p = peers(4)
    p = [dataclasses.replace(x, net_income_ntm=-1.0) for x in p[:2]] + p[2:]   # only 2 valid P/E
    c = assess_comps(comps(p=p))
    assert any("P/E NTM" in u for u in c.unmeasured)
    assert "Median of 2 multiples" in finding(c, "valuation").text


def test_negative_margin_target():
    t = target(ebitda_ltm=-100.0, ebit_ltm=-200.0)    # EV/EBITDA NM, margin -8%
    c = assess_comps(comps(t))
    m = finding(c, "margin")
    assert m.target == pytest.approx(-0.08) and m.severity == CAUTION
    assert m.gap == pytest.approx(-28.0)
    assert m.text == "EBITDA margin -8% vs peer median 20%: 28 points lower"
    assert any("EV/EBITDA" in u for u in c.unmeasured)


def test_negative_peer_margins_enter_the_median():
    p = peers(4, ebitda_ltm=-100.0, ebit_ltm=-200.0)
    c = assess_comps(comps(p=p))
    assert finding(c, "margin").peers == pytest.approx(-0.08)


def test_too_few_peers_is_caution_with_a_finding():
    c = assess_comps(comps(p=peers(2)))
    assert c.level == CAUTION
    assert finding(c, "peer_count").severity == CAUTION
    assert "Only 2 peers" in finding(c, "peer_count").text


def test_no_target_is_caution():
    c = assess_comps(build_comps(peers(), None))
    assert c.level == CAUTION and "no target" in finding(c, "evidence").text


def test_nan_and_none_never_crash():
    t = target(revenue_ltm=None, ebitda_ltm=float("nan"))
    c = assess_comps(comps(t))
    assert c.level in (OK, CAUTION, POOR)
    assert "margin" not in keys(c) and "growth" not in keys(c)


# =============================================================================================
# Message
# =============================================================================================

def test_message_lists_causes_and_what_to_do():
    c = assess_comps(comps(target(2875.0, ebitda_ltm=500.0)))
    msg = c.message()
    assert msg.startswith(c.headline)
    for f in c.reasons:
        assert f.text in msg
    assert "Check that the peers" in msg
    assert "Other peer sets" not in msg


def test_message_names_alternatives_only_when_given():
    base = assess_comps(comps(target(2875.0)))
    assert "Closest by description" not in base.message()
    with_alt = assess_comps(comps(target(2875.0)), alternatives=("Closest by description", "Same industry"))
    msg = with_alt.message()
    assert "Other peer sets are available: Closest by description, Same industry." in msg
    # an explicit argument overrides, and an empty tuple removes the line
    assert "Same size" in with_alt.message(("Same size",))
    assert "Other peer sets" not in with_alt.message(())


def test_ok_message_never_mentions_alternatives():
    c = assess_comps(comps(), alternatives=("Closest by description",))
    assert c.level == OK and "Closest" not in c.message()


def test_unmeasured_metrics_are_listed_in_the_message():
    c = assess_comps(comps(target(2875.0, ebitda_ltm=None)))
    assert "Not measurable" in c.message() and "EBITDA margin" in c.message()


def test_result_objects_are_frozen():
    c = assess_comps(comps())
    with pytest.raises(dataclasses.FrozenInstanceError):
        c.level = POOR
    with pytest.raises(dataclasses.FrozenInstanceError):
        ComparabilityConfig().margin_gap_pts = 1.0
    assert isinstance(c, ComparabilityCheck) and all(isinstance(f, Finding) for f in c.findings)


# =============================================================================================
# assess_screen: screening data only
# =============================================================================================

def frame(margins, growths):
    return pd.DataFrame({"ebitda_margin": margins, "revenue_growth": growths})


def test_screen_ok():
    c = assess_screen(0.20, 0.10, frame([0.18, 0.22, 0.20, 0.25], [0.08, 0.12, 0.10, 0.09]))
    assert c.level == OK and c.message() == c.headline


def test_screen_margin_gap_is_caution():
    c = assess_screen(0.40, 0.10, frame([0.18, 0.22, 0.20, 0.25], [0.08, 0.12, 0.10, 0.09]))
    assert c.level == CAUTION and [f.key for f in c.reasons] == ["margin"]


def test_screen_margin_and_growth_gaps_are_poor():
    c = assess_screen(0.40, 0.60, frame([0.18, 0.22, 0.20, 0.25], [0.08, 0.12, 0.10, 0.09]))
    assert c.level == POOR
    assert "both margin and growth" in c.headline


def test_screen_boundaries():
    p = frame([0.20] * 4, [0.10] * 4)
    assert assess_screen(0.35, 0.10, p).level == CAUTION
    assert assess_screen(0.3499, 0.10, p).level == OK
    assert assess_screen(0.20, 0.30, p).level == CAUTION
    assert assess_screen(0.20, 0.2999, p).level == OK


def test_screen_missing_target_margin_is_listed_not_ok_by_default():
    p = frame([0.2] * 4, [0.1] * 4)
    c = assess_screen(None, 0.10, p)               # bank: no EBITDA margin, growth still measurable
    assert c.level == OK and "margin" not in keys(c) and c.unmeasured
    none = assess_screen(None, None, p)
    assert none.level == CAUTION and "too little evidence" in finding(none, "evidence").text


def test_screen_nan_and_too_few_peers():
    p = frame([np.nan, 0.2, np.nan, 0.22], [0.1, np.nan, 0.1, 0.1])
    c = assess_screen(0.2, 0.1, p)                  # only 2 usable margins: median left out
    assert "margin" not in keys(c) and "growth" in keys(c)
    small = assess_screen(0.2, 0.1, frame([0.2, 0.2], [0.1, 0.1]))
    assert small.level == CAUTION and finding(small, "peer_count").severity == CAUTION
    empty = assess_screen(0.2, 0.1, pd.DataFrame())
    assert empty.level == CAUTION


def test_screen_negative_target_margin():
    c = assess_screen(-0.10, 0.10, frame([0.2] * 4, [0.1] * 4))
    assert finding(c, "margin").text == "EBITDA margin -10% vs peer median 20%: 30 points lower"
    assert c.level == CAUTION


def test_screen_alternatives_not_in_signature_but_message_accepts_them():
    c = assess_screen(0.40, 0.10, frame([0.2] * 4, [0.1] * 4))
    assert "Same industry" in c.message(("Same industry",))
    assert "Same industry" not in c.message()


# =============================================================================================
# Zero / negative / missing / non-finite inputs never raise
# =============================================================================================

def test_implied_price_at_or_below_zero_is_extreme_not_a_crash():
    # Net debt of 5,000 against a market cap of 100: the peer-implied enterprise value is far below the
    # debt, so the implied equity value is negative. Used to raise ValueError (log of a non-positive).
    t = make_company("TGT", market_cap=100.0, price=1.0, total_debt=5000.0)
    r = comps(t)
    assert r.sanity.gap <= -1
    c = assess_comps(r)
    f = finding(c, "implied_price")
    assert f.severity == POOR and c.level == POOR
    assert "at or below zero" in f.text and "net debt exceeds" in f.text
    assert "nan" not in f.text.lower()
    assert c.message()   # the banner renders


def test_implied_price_exactly_zero_is_extreme():
    c = assess_comps(comps())
    r = comps()
    s = dataclasses.replace(r.sanity, central_price=0.0, gap=-1.0)
    fake = type("R", (), {"sanity": s, "implied": {}})()
    f = __import__("comps.calc.comparability", fromlist=["x"])._implied_finding(fake, ComparabilityConfig())
    assert f.severity == POOR and "at or below zero" in f.text
    assert c.level == OK


def test_market_price_none_or_zero_or_nan_leaves_implied_price_out():
    from comps.calc.comparability import _implied_finding
    r = comps()
    for market in (None, 0.0, -5.0, float("nan"), float("inf")):
        s = dataclasses.replace(r.sanity, market_price=market, gap=0.2)
        fake = type("R", (), {"sanity": s, "implied": {}})()
        assert _implied_finding(fake, ComparabilityConfig()) is None
    for gap in (None, float("nan"), float("inf")):
        s = dataclasses.replace(r.sanity, gap=gap)
        fake = type("R", (), {"sanity": s, "implied": {}})()
        assert _implied_finding(fake, ComparabilityConfig()) is None


def test_sanity_that_raises_is_tolerated():
    from comps.calc.comparability import _implied_finding

    class Bad:
        @property
        def sanity(self):
            raise TypeError("price is None")
    assert _implied_finding(Bad(), ComparabilityConfig()) is None


def test_peer_median_zero_or_negative_leaves_multiple_out():
    # Peers with negative earnings: P/E is NM for them, the other multiples still work.
    ps = peers(4, net_income_ntm=-50.0, eps_ntm=-0.5)
    c = assess_comps(comps(p=ps))
    assert c.level in (OK, CAUTION, POOR)
    assert any("P/E NTM" in u for u in c.unmeasured)
    # Peers with zero EBITDA: EV/EBITDA median is not positive.
    c0 = assess_comps(comps(p=peers(4, ebitda_ltm=0.0)))
    assert any("EV/EBITDA" in u for u in c0.unmeasured)


def test_target_negative_multiple_leaves_it_out():
    c = assess_comps(comps(target(ebitda_ltm=-100.0, net_income_ntm=-50.0, eps_ntm=-0.5)))
    assert any("EV/EBITDA" in u for u in c.unmeasured) and any("P/E NTM" in u for u in c.unmeasured)
    assert finding(c, "valuation").text    # EV/Revenue still there


def test_extreme_multiple_ratio_does_not_overflow():
    from comps.calc.comparability import _ratio_text
    assert "x the peer median" in _ratio_text(1500.0)
    assert "x the peer median" in _ratio_text(-1500.0)


def test_nan_and_inf_company_fields_do_not_raise():
    t = target(revenue_ltm=float("nan"), ebitda_ltm=float("inf"))
    c = assess_comps(comps(t))
    assert c.level in (OK, CAUTION, POOR)


# =============================================================================================
# Financial targets: equity multiples only for the valuation finding
# =============================================================================================

BANK = dict(sector="Financial Services", industry="Banks - Diversified", ebitda_ltm=None, ebit_ltm=None)


def bank_case():
    # P/E in line with the peers (10x) but a revenue figure one fifth the size, so EV/Revenue is 5x the
    # peers'. An operating company would be flagged on that; for a bank it must not be.
    t = target(1000.0, revenue_ltm=250.0, revenue_ntm=275.0, **BANK)
    ps = peers(4, **BANK)
    return comps(t, ps)


def test_financial_target_uses_pe_only():
    c = assess_comps(bank_case())
    v = finding(c, "valuation")
    assert v.severity == OK
    assert "P/E NTM" in v.text and "financial company" in v.text and "only P/E is used" in v.text
    assert not any("EV/Revenue" in u for u in c.unmeasured)   # EV/Revenue was never a candidate


def test_same_numbers_for_an_operating_company_do_flag_ev_revenue():
    t = target(1000.0, revenue_ltm=250.0, revenue_ntm=275.0, ebitda_ltm=None, ebit_ltm=None)
    c = assess_comps(comps(t, peers(4, ebitda_ltm=None, ebit_ltm=None)))
    v = finding(c, "valuation")
    assert v.severity != OK and "financial company" not in v.text    # no sector rule: EV/Revenue votes


def test_financial_pe_ltm_fallback_when_ntm_not_measurable():
    t = target(1000.0, **BANK)
    ps = peers(4, net_income_ntm=None, eps_ntm=None, **BANK)
    c = assess_comps(comps(t, ps))
    v = finding(c, "valuation")
    assert "P/E LTM" in v.text and "financial company" in v.text


def test_financial_implied_price_flag_unchanged_and_explained():
    # Severity follows D-046 exactly; only a plain sentence is added for a financial company.
    t = target(5000.0, **BANK)
    r = comps(t, peers(4, **BANK))
    c = assess_comps(r)
    f = finding(c, "implied_price")
    assert (f.severity != OK) == r.sanity.triggered
    if r.sanity.triggered:
        assert "P/E-implied" in f.text
    plain = assess_comps(comps(target(5000.0), peers(4)))
    assert "P/E-implied" not in finding(plain, "implied_price").text


def test_loss_making_tech_target_keeps_ev_revenue():
    # Negative EBITDA and earnings: EV/EBITDA and P/E are NM, EV/Revenue is the multiple people use.
    t = target(3000.0, sector="Technology", industry="Software - Application",
               ebitda_ltm=-100.0, ebit_ltm=-150.0, net_income_ltm=-120.0, net_income_ntm=-50.0, eps_ntm=-0.5)
    c = assess_comps(comps(t, peers(4)))
    v = finding(c, "valuation")
    assert "EV/Revenue" in v.text and "financial company" not in v.text


def test_loss_making_target_without_sector_is_not_financial():
    # Fallback signal needs NO EBITDA at all; a negative EBITDA is still an EBITDA.
    t = target(3000.0, sector=None, industry=None, ebitda_ltm=-100.0, net_income_ntm=-50.0, eps_ntm=-0.5)
    c = assess_comps(comps(t, peers(4, sector=None, industry=None)))
    assert "financial company" not in finding(c, "valuation").text


def test_normal_target_unaffected():
    c = assess_comps(comps())
    assert "financial company" not in finding(c, "valuation").text
    assert c.level == OK


def test_missing_sector_fallback_uses_no_ebitda_signal():
    nosec = dict(sector=None, industry=None, ebitda_ltm=None, ebit_ltm=None)
    t = target(1000.0, revenue_ltm=250.0, revenue_ntm=275.0, **nosec)
    c = assess_comps(comps(t, peers(4, **nosec)))
    assert "financial company" in finding(c, "valuation").text


def test_payments_like_company_keeps_ev_multiples():
    t = target(1000.0, sector="Financial Services", industry="Credit Services")
    c = assess_comps(comps(t, peers(4)))
    assert "financial company" not in finding(c, "valuation").text


def test_insurer_and_capital_markets_are_financial():
    for ind in ("Insurance - Diversified", "Insurance - Property & Casualty", "Capital Markets"):
        t = target(1000.0, sector="Financial Services", industry=ind, ebitda_ltm=None, ebit_ltm=None)
        c = assess_comps(comps(t, peers(4)))
        assert "financial company" in finding(c, "valuation").text, ind
