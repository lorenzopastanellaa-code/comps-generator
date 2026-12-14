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


# =============================================================================================
# Structural findings: ownership (D-065) and peer mix (D-068)
#
# These tests use peers with DIFFERENT revenue. The `peers()` helper above makes every peer an exact
# clone of the target (same revenue to the unit, same EBITDA, same currency), and the ownership rule
# reads "same consolidated revenue" as "one consolidates the other".
# =============================================================================================

from comps.calc.comparability import is_financial  # noqa: E402


def distinct_peers(n=10, **kw):
    """Peers that look like the target (20% EBITDA margin, +10% NTM growth, same multiples within a
    few percent) but each report their own revenue, so no two companies look like one business."""
    out = []
    for i in range(n):
        rev = 1260.0 + 37.0 * i
        fields = dict(revenue_ltm=rev, ebitda_ltm=0.20 * rev, revenue_ntm=1.10 * rev)
        fields.update(kw)
        out.append(make_company(f"P{i}", **fields))
    return out


def with_changes(companies, changes):
    """Copy of the list where companies[i] gets the field changes in changes[i]."""
    return [dataclasses.replace(c, **changes[i]) if i in changes else c for i, c in enumerate(companies)]


def mix_comps(changes, n=10, **target_kw):
    t = target(**target_kw)
    return comps(t, with_changes(distinct_peers(n), changes))


def test_baseline_for_structural_tests_is_ok_with_no_structural_note():
    c = assess_comps(comps(target(), distinct_peers()))
    assert c.level == OK and c.notes == ()
    assert "ownership" not in keys(c)
    assert finding(c, "peer_mix").severity == OK and finding(c, "peer_mix").gap == 0


# --- ownership --------------------------------------------------------------------------------------

def test_clones_with_identical_revenue_are_not_flagged_by_the_comparability_check():
    # The "same revenue" rule lives in build_comps and needs minority interest of at least 10% of the
    # holder's market cap. The default company has 4%, so identical-revenue clones are not a holding.
    c = assess_comps(comps())
    assert "ownership" not in keys(c) and c.level == OK


def test_holding_and_operating_pair_found_by_build_comps_is_listed():
    hold = make_company("HOLD", name="Holding SE", market_cap=400.0, price=4.0, minority_interest=100.0)
    opco = make_company("OPCO", name="Operating SA", market_cap=1200.0, price=12.0)
    others = distinct_peers(3)
    c = assess_comps(comps(target(revenue_ltm=1111.0, ebitda_ltm=222.2, revenue_ntm=1222.0),
                           [hold, opco] + others))
    own = finding(c, "ownership")
    assert c.level == CAUTION
    assert "HOLD (holding company of Operating SA" in own.text
    assert "OPCO" not in own.text.replace("Operating SA", "")


def test_shared_multi_word_name_closely_held_in_another_country_is_listed():
    t = target(name="Tata Motors Limited", country="India")
    peers_ = with_changes(distinct_peers(), {3: dict(name="Tata Motors Jaguar Land Rover", country="United Kingdom",
                                                     insiders_held=0.70)})
    c = assess_comps(comps(t, peers_))
    assert "P3 (likely a listed subsidiary or affiliate of the target" in finding(c, "ownership").text


def test_shared_single_word_name_is_not_enough_inside_the_table():
    # No name-frequency function is available here, so a one-word name never links two companies.
    t = target(name="Unilever PLC", country="United Kingdom")
    peers_ = with_changes(distinct_peers(), {3: dict(name="Hindustan Unilever Limited", country="India",
                                                     insiders_held=0.62)})
    assert "ownership" not in keys(assess_comps(comps(t, peers_)))


def test_same_pair_without_enough_minority_interest_is_not_listed():
    hold = make_company("HOLD", name="Holding SE", market_cap=400.0, price=4.0, minority_interest=20.0)
    opco = make_company("OPCO", name="Operating SA", market_cap=1200.0, price=12.0)
    c = assess_comps(comps(target(revenue_ltm=1111.0, ebitda_ltm=222.2, revenue_ntm=1222.0),
                           [hold, opco] + distinct_peers(3)))
    assert "ownership" not in keys(c)


def test_related_peer_makes_the_set_caution_even_when_everything_else_is_in_line():
    reason = "listed subsidiary of the target (added by hand)"
    c = assess_comps(comps(target(), distinct_peers()), related={"P3": reason})
    own = finding(c, "ownership")
    assert c.level == CAUTION and own.severity == CAUTION and own.gap == 1
    assert "P3" in own.text and reason in own.text
    assert [f.key for f in c.reasons] == ["ownership"]
    assert "not independent companies" in c.headline
    assert reason in c.message() and "Not independent" in c.message()


def test_related_tickers_not_in_the_table_are_ignored():
    c = assess_comps(comps(target(), distinct_peers()), related={"NOTHERE": "parent of the target"})
    assert c.level == OK and "ownership" not in keys(c)


def test_peer_naming_the_target_as_parent_is_found_without_related():
    t = target(name="Target Motors Limited")
    peers_ = with_changes(distinct_peers(), {2: dict(parent_name="Target Motors")})
    c = assess_comps(comps(t, peers_))
    own = finding(c, "ownership")
    assert c.level == CAUTION
    assert "P2" in own.text and "listed subsidiary of the target" in own.text


def test_two_peers_linked_to_each_other_are_reported_as_a_pair():
    peers_ = with_changes(distinct_peers(), {
        1: dict(name="Hindustan Widgets Limited", parent_name="Global Widgets plc"),
        4: dict(name="Global Widgets plc"),
    })
    c = assess_comps(comps(target(), peers_))
    own = finding(c, "ownership")
    assert c.level == CAUTION
    assert "P1 and P4 (one is the parent or holding company of the other)" in own.text
    assert own.gap == 1                                          # one item: the pair, not each alone


def test_holding_structure_peer_is_listed_with_the_dagger_explanation():
    # Minorities hold 50% of the market cap at book and take 60% of the profit.
    peers_ = with_changes(distinct_peers(), {5: dict(minority_interest=500.0, minority_income_share=0.60)})
    c = assess_comps(comps(target(), peers_))
    own = finding(c, "ownership")
    assert c.level == CAUTION
    assert "P5 (holding structure" in own.text and "EV multiples are left out of the statistics" in own.text


def test_a_target_that_is_a_holding_structure_is_mentioned():
    c = assess_comps(comps(target(minority_interest=500.0, minority_income_share=0.60), distinct_peers()))
    own = finding(c, "ownership")
    assert c.level == CAUTION
    assert "the target itself (holding structure" in own.text


def test_named_peer_in_related_takes_the_given_reason_over_the_computed_one():
    peers_ = with_changes(distinct_peers(), {0: dict(minority_interest=500.0, minority_income_share=0.60)})
    c = assess_comps(comps(target(), peers_), related={"P0": "added by hand"})
    own = finding(c, "ownership")
    assert "P0 (added by hand)" in own.text and own.gap == 1


# --- peer mix ---------------------------------------------------------------------------------------

def test_three_of_ten_peers_in_another_sector_is_caution_and_names_them():
    c = assess_comps(mix_comps({i: dict(sector="Technology") for i in (1, 4, 7)}))
    mix = finding(c, "peer_mix")
    assert c.level == CAUTION and mix.severity == CAUTION and mix.gap == 3
    for tk in ("P1", "P4", "P7"):
        assert f"{tk} (Technology)" in mix.text
    assert "3 of 10 peers are a different kind of business" in mix.text
    assert "mixes different kinds of business" in c.headline


def test_two_of_ten_peers_in_another_sector_stays_ok_with_a_note():
    c = assess_comps(mix_comps({i: dict(sector="Technology") for i in (2, 6)}))
    mix = finding(c, "peer_mix")
    assert c.level == OK and mix.severity == OK and mix.gap == 2
    assert c.notes == (mix.text,)
    assert "- Note: 2 of 10 peers are a different kind of business" in c.message()
    assert not c.triggered


def test_one_outsider_uses_singular_wording():
    c = assess_comps(mix_comps({3: dict(sector="Technology")}))
    assert "1 of 10 peers is a different kind of business" in finding(c, "peer_mix").text


def test_share_threshold_is_30_percent_and_configurable():
    changes = {i: dict(sector="Technology") for i in (0, 1)}
    strict = ComparabilityConfig(mix_share=0.20)
    c = assess_comps(mix_comps(changes), strict)
    assert c.level == CAUTION and finding(c, "peer_mix").severity == CAUTION


def test_different_industry_with_a_margin_gap_of_15_points_counts_as_different():
    # Same sector, other industry, EBITDA margin 35% vs the target's 20%: two signals, so it counts.
    odd = dict(industry="Specialty Retail", ebitda_ltm=0.35 * 1300.0, revenue_ltm=1300.0, revenue_ntm=1430.0)
    c = assess_comps(mix_comps({8: odd}))
    mix = finding(c, "peer_mix")
    assert mix.gap == 1 and "P8 (Specialty Retail, EBITDA margin 35% vs 20%)" in mix.text


def test_different_industry_with_a_small_margin_gap_does_not_count():
    # Other industry but a margin only 10 points away: the provider's industries are narrow, this is fine.
    odd = dict(industry="Specialty Retail", ebitda_ltm=0.30 * 1300.0, revenue_ltm=1300.0, revenue_ntm=1430.0)
    c = assess_comps(mix_comps({8: odd}))
    assert finding(c, "peer_mix").gap == 0 and c.notes == ()


def test_same_industry_with_a_big_margin_gap_does_not_count():
    # A margin gap alone is the margin finding's business, not the peer mix's.
    odd = dict(ebitda_ltm=0.45 * 1300.0, revenue_ltm=1300.0, revenue_ntm=1430.0)
    assert finding(assess_comps(mix_comps({8: odd})), "peer_mix").gap == 0


def test_all_peers_in_the_same_business_is_an_ok_finding_without_a_note():
    c = assess_comps(mix_comps({}))
    mix = finding(c, "peer_mix")
    assert mix.severity == OK and mix.gap == 0 and c.notes == ()
    assert "All 10 peers are the same kind of business as the target (Machinery)" in mix.text


def test_target_without_sector_gets_no_peer_mix_finding():
    c = assess_comps(mix_comps({i: dict(sector="Technology") for i in range(5)}, sector=None))
    assert "peer_mix" not in keys(c)


def test_fewer_than_three_classified_peers_gives_no_peer_mix_finding():
    # Eight of ten peers have no sector at all: only two can be classified.
    changes = {i: dict(sector=None) for i in range(8)}
    c = assess_comps(mix_comps(changes))
    assert "peer_mix" not in keys(c)
    c = assess_comps(comps(target(), distinct_peers(2)))
    assert "peer_mix" not in keys(c)


def test_unclassified_peers_are_not_counted_as_different():
    changes = {0: dict(sector=None), 1: dict(sector=None), 2: dict(sector="Technology")}
    mix = finding(assess_comps(mix_comps(changes)), "peer_mix")
    assert "1 of 8 peers" in mix.text


def test_peer_mix_names_at_most_six_and_counts_the_rest():
    c = assess_comps(mix_comps({i: dict(sector="Technology") for i in range(8)}))
    text = finding(c, "peer_mix").text
    assert "8 of 10 peers are" in text and "and 2 more" in text and "P7" not in text


# --- structural findings never decide "poor" ---------------------------------------------------------

def test_structural_findings_alone_are_caution_never_poor():
    changes = {i: dict(sector="Technology") for i in range(10)}          # every peer in another sector
    c = assess_comps(mix_comps(changes), related={"P0": "listed subsidiary of the target"})
    assert c.level == CAUTION
    assert {f.key for f in c.reasons} == {"ownership", "peer_mix"}
    assert "mixes different kinds of business and includes companies that are not independent" in c.headline


def test_a_poor_verdict_stays_poor_with_structural_findings():
    c = assess_comps(comps(target(5000.0), distinct_peers()), related={"P0": "added by hand"})
    assert c.level == POOR
    assert finding(c, "ownership").severity == CAUTION
    assert "very different multiple" in c.headline


def test_a_structural_finding_does_not_hide_a_valuation_caution():
    c = assess_comps(comps(target(2200.0), distinct_peers()), related={"P0": "added by hand"})     # ~2.2x the peers
    assert c.level == CAUTION
    assert {"valuation", "ownership"} <= {f.key for f in c.reasons}
    assert "premium or discount" in c.headline                 # the headline stays about the valuation gap
    assert "Not independent" in c.message()                    # while the ownership line is still listed


# --- screening-stage check -------------------------------------------------------------------------

def screen_frame(n=5):
    return pd.DataFrame({"ebitda_margin": [0.20] * n, "revenue_growth": [0.10] * n},
                        index=[f"S{i}" for i in range(n)])


def test_screen_reports_only_related_tickers_that_are_in_the_peers_frame():
    related = {"S1": "listed subsidiary of the target", "ELSEWHERE": "parent of the target"}
    c = assess_screen(0.20, 0.10, screen_frame(), related=related)
    own = finding(c, "ownership")
    assert c.level == CAUTION and own.gap == 1
    assert "S1 (listed subsidiary of the target)" in own.text and "ELSEWHERE" not in own.text


def test_screen_related_only_for_tickers_not_shown_gives_no_finding():
    c = assess_screen(0.20, 0.10, screen_frame(), related={"ELSEWHERE": "parent of the target"})
    assert c.level == OK and "ownership" not in keys(c)


def test_screen_without_related_has_no_ownership_finding():
    c = assess_screen(0.20, 0.10, screen_frame())
    assert c.level == OK and "ownership" not in keys(c)


def test_screen_ownership_alone_is_caution_not_poor():
    c = assess_screen(0.20, 0.10, screen_frame(), related={"S0": "x", "S1": "y", "S2": "z"})
    assert c.level == CAUTION and finding(c, "ownership").gap == 3


# --- is_financial (public) -----------------------------------------------------------------------------

def test_is_financial_true_for_a_bank_target():
    res = comps(target(sector="Financial Services", industry="Banks - Diversified"), distinct_peers(4))
    assert is_financial(res) is True


def test_is_financial_false_for_an_operating_company_and_for_payment_networks():
    assert is_financial(comps(target(), distinct_peers(4))) is False
    pay = target(sector="Financial Services", industry="Credit Services")
    assert is_financial(comps(pay, distinct_peers(4))) is False


def test_is_financial_false_without_a_target():
    res = build_comps(distinct_peers(4))
    assert res.target is None and is_financial(res) is False
