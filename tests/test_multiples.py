"""EV build-up, multiples, NM handling, outliers, summary stats, implied valuation."""

from dataclasses import replace
from datetime import date

import numpy as np
import pytest

from comps.calc.multiples import (
    MULTIPLE_SPECS,
    CompsConfig,
    CurrencyMismatchError,
    build_comps,
    build_ev,
    compute_company,
    compute_multiple,
    company_currency,
    format_ev_walkthrough,
    implied_valuation,
    peer_stats,
    summary_stats,
)
from comps.data.fx import FxQuote, convert_company
from tests.conftest import make_company

# Base company: market cap 1,000 + debt 300 + preferred 10 + minority 40 - cash 100 = EV 1,250
EV = 1250.0


class StubFx:
    name = "stub"
    RATES = {"EUR": 1.10, "GBP": 1.25, "JPY": 0.0065}

    def rate(self, base, quote, as_of):
        return FxQuote(base, quote, 1.0 if base == quote else self.RATES[base], as_of, "stub")


def usd(c):
    return convert_company(c, "USD", date(2026, 12, 11), StubFx())


# =============================================================================================
# EV bridge
# =============================================================================================

def test_ev_build_up_components():
    b = build_ev(make_company())
    assert (b.market_cap, b.total_debt, b.preferred_equity, b.minority_interest, b.cash) == (1000, 300, 10, 40, 100)
    assert b.enterprise_value == EV
    assert b.net_debt == 200
    assert b.equity_to_ev_bridge == 250
    assert b.lease_liabilities == 50
    assert b.currency == "USD"


def test_ev_uses_our_market_cap_not_provider():
    b = build_ev(make_company(provider_market_cap=5000.0))
    assert b.market_cap == 1000


def test_leases_can_be_excluded():
    b = build_ev(make_company(), CompsConfig(include_leases=False))
    assert b.total_debt == 250 and b.lease_liabilities == 0
    assert b.enterprise_value == EV - 50
    assert any("Lease liabilities" in f for f in b.flags)


def test_lease_exclusion_with_unknown_leases_changes_nothing():
    b = build_ev(make_company(lease_liabilities=None), CompsConfig(include_leases=False))
    assert b.enterprise_value == EV


@pytest.mark.parametrize("field, label, ev", [
    ("total_debt", "Total debt", EV - 300),
    ("cash", "Cash", EV + 100),
    ("minority_interest", "Minority interest", EV - 40),
    ("preferred_equity", "Preferred equity", EV - 10),
])
def test_missing_balance_sheet_item_is_blank_and_flagged(field, label, ev):
    b = build_ev(make_company(**{field: None}))
    assert getattr(b, field) is None
    assert b.enterprise_value == (None if field in ("total_debt", "cash") else ev)
    assert any(label in f and "not available" in f for f in b.flags)


def test_debt_free_company():
    b = build_ev(make_company(total_debt=0.0, lease_liabilities=None))
    assert b.enterprise_value == 1000 + 10 + 40 - 100
    assert not any("Total debt" in f for f in b.flags)


def test_negative_ev_makes_ev_multiples_nm_but_keeps_pe():
    cc = compute_company(make_company(cash=5000.0))
    assert cc.bridge.enterprise_value < 0
    for s in MULTIPLE_SPECS:
        m = cc.multiples[s.key]
        if s.numerator == "ev":
            assert m.is_nm, s.key
        elif s.metric_label == "LTM net income":
            assert m.value == pytest.approx(1000 / 80)
    assert cc.multiples["ev_ebitda_ltm"].nm_reason == "negative EV"
    assert any("Negative enterprise value" in f for f in cc.flags)


# =============================================================================================
# Currencies
# =============================================================================================

def test_mixed_currency_company_must_be_converted():
    hsbc = make_company(price_currency="GBP", financial_currency="USD", estimates_currency="USD")
    with pytest.raises(CurrencyMismatchError):
        build_ev(hsbc)
    converted = usd(hsbc)                       # GBP market cap -> USD at 1.25
    b = build_ev(converted)
    assert b.market_cap == pytest.approx(1250)
    assert b.enterprise_value == pytest.approx(1250 + 300 + 10 + 40 - 100)


def test_estimates_in_other_currency_must_be_converted():
    with pytest.raises(CurrencyMismatchError):
        company_currency(make_company(estimates_currency="EUR"))
    assert company_currency(make_company(estimates_currency=None)) == "USD"


def test_peers_in_different_currencies_rejected_until_converted():
    eur = make_company("EURCO", price_currency="EUR", financial_currency="EUR", estimates_currency="EUR")
    usd_co = make_company("USCO")
    with pytest.raises(CurrencyMismatchError):
        build_comps([eur, usd_co])
    res = build_comps([usd(eur), usd(usd_co)])
    assert res.currency == "USD"


def test_fx_conversion_leaves_multiples_unchanged():
    eur = make_company("EURCO", price_currency="EUR", financial_currency="EUR", estimates_currency="EUR")
    native = compute_company(eur)
    converted = compute_company(usd(eur))
    assert converted.bridge.enterprise_value == pytest.approx(EV * 1.10)
    for k in native.multiples:
        assert converted.multiples[k].value == pytest.approx(native.multiples[k].value) or native.multiples[k].is_nm


def test_mixed_currency_multiple_depends_on_fx():
    # Price in GBP, financials in USD: unconverted division would be wrong by the FX rate
    c = usd(make_company(price_currency="GBP", financial_currency="USD", estimates_currency="USD"))
    assert compute_company(c).multiples["pe_ltm"].value == pytest.approx(1250 / 80)


# =============================================================================================
# Multiples and NM rules
# =============================================================================================

def test_multiples_values():
    m = compute_company(make_company()).multiples
    assert m["ev_revenue_ltm"].value == pytest.approx(EV / 1250)      # 1.0x
    assert m["ev_revenue_ntm"].value == pytest.approx(EV / 1375)
    assert m["ev_ebitda_ltm"].value == pytest.approx(EV / 250)        # 5.0x
    assert m["ev_ebit_ltm"].value == pytest.approx(EV / 125)          # 10.0x
    assert m["pe_ltm"].value == pytest.approx(1000 / 80)              # 12.5x on equity, not EV
    assert m["pe_ntm"].value == pytest.approx(10.0 / 1.0)             # price / NTM EPS


def test_pe_uses_equity_value_not_ev():
    a = compute_company(make_company()).multiples["pe_ltm"].value
    b = compute_company(make_company(total_debt=900.0)).multiples["pe_ltm"].value
    assert a == b


@pytest.mark.parametrize("field, value, key, reason", [
    ("ebitda_ltm", -50.0, "ev_ebitda_ltm", "negative LTM EBITDA"),
    ("ebitda_ltm", 0.0, "ev_ebitda_ltm", "LTM EBITDA is zero"),
    ("ebitda_ltm", None, "ev_ebitda_ltm", "LTM EBITDA not available"),
    ("ebit_ltm", -1.0, "ev_ebit_ltm", "negative LTM EBIT"),
    ("net_income_ltm", -80.0, "pe_ltm", "negative LTM net income"),
    ("revenue_ntm", None, "ev_revenue_ntm", "NTM revenue not available"),
])
def test_nm_for_bad_denominators(field, value, key, reason):
    m = compute_company(make_company(**{field: value})).multiples[key]
    assert m.is_nm and m.value is None
    assert m.nm_reason == reason
    assert m.display() == "NM"


def test_ntm_ebitda_unavailable_from_yfinance_is_nm():
    m = compute_company(make_company()).multiples
    assert m["ev_ebitda_ntm"].is_nm and m["ev_ebit_ntm"].is_nm


def test_compute_multiple_directly():
    assert compute_multiple(100, 10).value == 10
    assert compute_multiple(-100, 10).nm_reason == "negative numerator"
    assert compute_multiple(None, 10).is_nm
    assert compute_multiple(1500, 10, outlier_cap=100).outlier
    assert not compute_multiple(1000, 10, outlier_cap=100).outlier    # exactly at cap: not an outlier


def test_outlier_flagged_but_value_kept():
    cc = compute_company(make_company(ebitda_ltm=5.0))                   # 1250 / 5 = 250x
    m = cc.multiples["ev_ebitda_ltm"]
    assert m.value == pytest.approx(250) and m.outlier
    assert m.display() == "250.0x*"
    assert any("outlier cap" in f for f in cc.flags)


def test_outlier_caps_configurable():
    cc = compute_company(make_company(), CompsConfig(outlier_caps={"EV/EBITDA": 4.0}))
    assert cc.multiples["ev_ebitda_ltm"].outlier                          # 5.0x > 4x


def test_company_warnings_carried_into_flags():
    cc = compute_company(make_company(warnings=("Total debt exceeds market cap: captive finance",)))
    assert "Total debt exceeds market cap: captive finance" in cc.flags


# =============================================================================================
# Summary statistics
# =============================================================================================

def test_summary_stats_match_excel_percentile_inc():
    s = summary_stats([5.0, 7.0, 8.0, 10.0, 20.0])
    assert (s.n, s.max, s.min, s.median) == (5, 20.0, 5.0, 8.0)
    assert s.mean == pytest.approx(10.0)
    assert s.p25 == pytest.approx(7.0)      # Excel PERCENTILE.INC({5,7,8,10,20}, 0.25) = 7
    assert s.p75 == pytest.approx(10.0)
    s4 = summary_stats([1.0, 2.0, 3.0, 4.0])
    assert s4.p25 == pytest.approx(1.75)    # Excel: 1.75 (interpolated)
    assert s4.p75 == pytest.approx(3.25)
    assert s4.median == pytest.approx(2.5)


def test_summary_stats_single_and_empty():
    s = summary_stats([6.0])
    assert s.p25 == s.median == s.p75 == 6.0
    e = summary_stats([])
    assert e.n == 0 and e.median is None and e.max is None


def _peers_with_ebitda(values):
    return [compute_company(make_company(f"P{i}", ebitda_ltm=v)) for i, v in enumerate(values)]


def test_stats_exclude_nm_and_outliers():
    # EV 1,250 / EBITDA -> 5x, 10x, 12.5x, NM (negative), NM (missing), 250x (outlier)
    peers = _peers_with_ebitda([250.0, 125.0, 100.0, -10.0, None, 5.0])
    s = peer_stats(peers, "ev_ebitda_ltm", CompsConfig())
    assert s.n == 3
    assert s.median == pytest.approx(10.0)
    assert s.mean == pytest.approx((5 + 10 + 12.5) / 3)
    assert len(s.excluded) == 3
    assert any("outlier" in x for x in s.excluded) and any("negative" in x for x in s.excluded)


def test_outliers_can_be_kept_in_stats():
    peers = _peers_with_ebitda([250.0, 125.0, 5.0])
    s = peer_stats(peers, "ev_ebitda_ltm", CompsConfig(exclude_outliers_from_stats=False))
    assert s.n == 3 and s.max == pytest.approx(250.0)


def test_all_nm_gives_empty_stats():
    s = peer_stats(_peers_with_ebitda([-1.0, None]), "ev_ebitda_ltm", CompsConfig())
    assert s.n == 0 and s.median is None


# =============================================================================================
# Implied valuation
# =============================================================================================

def test_implied_valuation_ev_multiple():
    peers = _peers_with_ebitda([250.0, 125.0, 100.0])                   # 5x, 10x, 12.5x
    target = compute_company(make_company("TGT", ebitda_ltm=200.0))
    stats = peer_stats(peers, "ev_ebitda_ltm", CompsConfig())
    iv = implied_valuation(target, stats, "ev_ebitda_ltm")
    assert iv.mid.multiple == pytest.approx(10.0)
    assert iv.mid.enterprise_value == pytest.approx(2000)               # 10x x 200
    assert iv.mid.equity_value == pytest.approx(2000 - 250)             # less debt, pref, MI; plus cash
    assert iv.mid.share_price == pytest.approx(17.5)                    # / 100 shares
    assert iv.low.multiple == pytest.approx(7.5) and iv.high.multiple == pytest.approx(11.25)
    assert iv.low.share_price < iv.mid.share_price < iv.high.share_price


def test_implied_valuation_pe_goes_equity_first():
    peers = [compute_company(make_company(f"P{i}", net_income_ltm=v)) for i, v in enumerate([100.0, 50.0])]
    target = compute_company(make_company("TGT", net_income_ltm=60.0))
    stats = peer_stats(peers, "pe_ltm", CompsConfig())                  # 10x, 20x -> median 15x
    iv = implied_valuation(target, stats, "pe_ltm")
    assert iv.mid.equity_value == pytest.approx(15 * 60)
    assert iv.mid.enterprise_value == pytest.approx(900 + 250)
    assert iv.mid.share_price == pytest.approx(9.0)


def test_implied_price_in_local_currency():
    peers = [compute_company(usd(make_company(f"P{i}", ebitda_ltm=v))) for i, v in enumerate([250.0, 125.0])]
    eur_target = make_company("TGT", price_currency="EUR", financial_currency="EUR", estimates_currency="EUR")
    target = compute_company(usd(eur_target))
    iv = implied_valuation(target, peer_stats(peers, "ev_ebitda_ltm", CompsConfig()), "ev_ebitda_ltm")
    assert iv.mid.share_price_local == pytest.approx(iv.mid.share_price / 1.10)


def test_implied_valuation_nm_cases():
    peers = _peers_with_ebitda([250.0])
    stats = peer_stats(peers, "ev_ebitda_ltm", CompsConfig())
    loss_maker = compute_company(make_company("TGT", ebitda_ltm=-20.0))
    assert implied_valuation(loss_maker, stats, "ev_ebitda_ltm").nm_reason.startswith("target LTM EBITDA")
    empty = peer_stats(_peers_with_ebitda([-1.0]), "ev_ebitda_ltm", CompsConfig())
    iv = implied_valuation(compute_company(make_company("TGT")), empty, "ev_ebitda_ltm")
    assert iv.nm_reason == "no valid peer multiples" and iv.mid is None


# =============================================================================================
# Comps table
# =============================================================================================

def test_build_comps_end_to_end():
    peers = [make_company(f"P{i}", ebitda_ltm=v) for i, v in enumerate([250.0, 125.0, 100.0, -5.0])]
    res = build_comps(peers, make_company("TGT"))
    assert res.stats["ev_ebitda_ltm"].n == 3                            # target not in stats
    assert res.implied["ev_ebitda_ltm"].mid is not None
    df = res.to_frame()
    assert list(df.index) == ["P0", "P1", "P2", "P3", "TGT"]
    assert df.loc["TGT", "role"] == "Target"
    assert np.isnan(df.loc["P3", "ev_ebitda_ltm"])                      # NM -> NaN in the frame
    assert df.loc["P0", "enterprise_value"] == EV
    sf = res.stats_frame()
    assert sf.loc["Median", "ev_ebitda_ltm"] == pytest.approx(10.0)
    assert sf.loc["N", "ev_ebitda_ltm"] == 3


def test_build_comps_validation():
    with pytest.raises(ValueError):
        build_comps([])
    with pytest.raises(ValueError):
        build_comps([make_company("A"), make_company("A")])
    with pytest.raises(ValueError):
        build_comps([make_company("A")], make_company("A"))


def test_build_comps_without_target():
    res = build_comps([make_company("A"), make_company("B")])
    assert res.target is None and res.implied == {}


def test_walkthrough_text():
    txt = format_ev_walkthrough(compute_company(usd(make_company(
        "EURCO", price_currency="EUR", financial_currency="EUR", estimates_currency="EUR"))))
    assert "ENTERPRISE VALUE" in txt and "STEP 1" in txt and "1 EUR = 1.1 USD" in txt
    assert "NM (NTM EBITDA not available)" in txt


# --- captive finance (D-047) and the sanity check (D-046) -------------------------------------------------

def test_captive_finance_excludes_ev_multiples_but_keeps_pe():
    from comps.calc.multiples import CompsConfig, build_comps

    peers = [make_company("A"), make_company("B", ebitda_ltm=125.0), make_company("CAP", ebitda_ltm=50.0)]
    cfg = CompsConfig(ev_stats_exclusions={"CAP": "Cap Finance"})
    res = build_comps(peers, make_company("TGT"), cfg)
    cap = res.peers[2]
    m = cap.multiples["ev_ebitda_ltm"]
    assert m.value == pytest.approx(1250 / 50) and m.excluded and not m.in_stats
    assert m.display().endswith("x†")
    assert cap.multiples["pe_ltm"].excluded is None                  # equity multiple still counts
    assert res.stats["ev_ebitda_ltm"].n == 2 and res.stats["pe_ltm"].n == 3
    assert any("CAP (captive finance" in e for e in res.stats["ev_ebitda_ltm"].excluded)
    assert any("Captive finance (Cap Finance)" in f for f in cap.flags)


def test_default_config_reads_captive_finance_yaml():
    from comps.calc.multiples import CompsConfig

    assert CompsConfig().ev_stats_exclusions["GM"] == "GM Financial"


def test_sanity_check_triggers_beyond_threshold():
    from comps.calc.multiples import build_comps

    peers = [make_company("A"), make_company("B")]
    ok = build_comps(peers, make_company("TGT"))
    assert ok.sanity.gap == pytest.approx(0.0, abs=1e-9) and not ok.sanity.triggered and ok.sanity.message() == ""
    # Same fundamentals, share price x3: every implied price is a third of the market price -> -67%
    dear = build_comps(peers, make_company("TGT", price=30.0, market_cap=3000.0))
    s = dear.sanity
    assert s.triggered and s.gap == pytest.approx(10.0 / 30.0 - 1, rel=1e-6)
    assert "may not be comparable" in s.message() and "67% below" in s.message()
    assert s.central_price == pytest.approx(10.0)


# =============================================================================================
# NTM basis check (D-066)
# =============================================================================================

from comps.calc.multiples import (  # noqa: E402
    HOLDING_PAIR_MIN_NCI,
    NTM_MARK,
    Multiple,
    _holdings_in_table,
    holding_structure,
    ntm_basis_gap,
)

BAND = (0.7, 1.5)
LTM_REV = 1250.0


def _ntm_company(ratio, growth=None):
    return make_company("N", revenue_ntm=LTM_REV * ratio, revenue_growth=growth)


def test_ntm_far_above_ltm_with_no_growth_is_flagged():
    # NTM revenue 2.1x LTM for a company with flat reported sales: the consensus is on another basis.
    why = ntm_basis_gap(_ntm_company(2.1, 0.0), BAND)
    assert why is not None and "2.1x LTM revenue" in why and "was flat year on year" in why
    assert "0%" not in why                                  # "+0%" / "-0%" would read like a typo
    # a small negative change that rounds to zero is "flat" too, never "-0%"
    assert "was flat year on year" in ntm_basis_gap(_ntm_company(2.1, -0.003), BAND)
    assert "grew +4% year on year" in ntm_basis_gap(_ntm_company(2.1, 0.04), BAND)


def test_ntm_far_above_ltm_is_not_flagged_for_a_fast_grower():
    # Reported quarter grew +120% y/y, so the band's top stretches to 1.5 x 2.2 = 3.3x and 2.1x is fine.
    assert ntm_basis_gap(_ntm_company(2.1, 1.2), BAND) is None
    assert ntm_basis_gap(_ntm_company(3.4, 1.2), BAND) is not None      # beyond even the stretched band


def test_ntm_far_below_ltm_with_no_growth_is_flagged():
    assert ntm_basis_gap(_ntm_company(0.65, 0.0), BAND) is not None


def test_ntm_far_below_ltm_is_not_flagged_for_a_shrinking_company():
    # Sales down 20% y/y: the band's bottom drops to 0.7 x 0.8 = 0.56x, so 0.65x is plausible.
    assert ntm_basis_gap(_ntm_company(0.65, -0.2), BAND) is None
    assert ntm_basis_gap(_ntm_company(0.50, -0.2), BAND) is not None


def test_ntm_without_reported_growth_uses_the_plain_band():
    assert ntm_basis_gap(_ntm_company(2.1, None), BAND) is not None
    assert ntm_basis_gap(_ntm_company(1.1, None), BAND) is None


def test_ntm_ordinary_growth_is_never_flagged():
    assert ntm_basis_gap(_ntm_company(1.10, 0.10), BAND) is None


def test_ntm_band_edges_are_inside_the_band():
    assert ntm_basis_gap(_ntm_company(1.5), BAND) is None
    assert ntm_basis_gap(_ntm_company(0.7), BAND) is None
    assert ntm_basis_gap(_ntm_company(1.5001), BAND) is not None
    assert ntm_basis_gap(_ntm_company(0.6999), BAND) is not None


def test_ntm_check_off_when_band_is_none():
    assert ntm_basis_gap(_ntm_company(5.0, 0.0), None) is None


@pytest.mark.parametrize("fields", [{"revenue_ntm": None}, {"revenue_ltm": None}, {"revenue_ltm": 0.0},
                                    {"revenue_ltm": -10.0}, {"revenue_ntm": 0.0}, {"revenue_ntm": -10.0}])
def test_ntm_check_needs_both_revenues_positive(fields):
    assert ntm_basis_gap(make_company("N", **fields), BAND) is None


def test_growth_of_minus_100_percent_or_worse_does_not_break_the_band():
    # A "-100%" quarter would make the band collapse to zero; it is ignored instead (plain band).
    assert ntm_basis_gap(_ntm_company(0.65, -1.0), BAND) is not None
    assert ntm_basis_gap(_ntm_company(0.65, -1.5), BAND) is not None


# =============================================================================================
# Holding structure (D-065)
# =============================================================================================

def _holder(nci=400.0, share=0.59, **kw):
    # market cap 1,000: minority interest of 400 is 40% of it
    return make_company("H", minority_interest=nci, minority_income_share=share, **kw)


def test_holding_structure_needs_both_tests():
    cfg = CompsConfig()
    why = holding_structure(_holder(), cfg)
    assert why is not None and "59%" in why and "40%" in why


def test_big_minority_balance_but_small_income_share_is_not_a_holding():
    # A large partly-owned subsidiary (book minorities 40% of market cap) that earns little: not enough.
    assert holding_structure(_holder(share=0.20), CompsConfig()) is None


def test_big_income_share_but_small_minority_balance_is_not_a_holding():
    assert holding_structure(_holder(nci=100.0, share=0.80), CompsConfig()) is None


def test_holding_structure_thresholds_are_inclusive():
    cfg = CompsConfig()
    assert holding_structure(_holder(nci=300.0, share=0.40), cfg) is not None      # exactly 30% and 40%
    assert holding_structure(_holder(nci=299.0, share=0.40), cfg) is None
    assert holding_structure(_holder(nci=300.0, share=0.39), cfg) is None


def test_holding_structure_thresholds_can_be_changed():
    c = _holder(nci=100.0, share=0.30)                                              # 10% and 30%
    assert holding_structure(c, CompsConfig()) is None
    loose = CompsConfig(holding_nci_to_market_cap=0.10, holding_minority_income_share=0.30)
    assert holding_structure(c, loose) is not None


@pytest.mark.parametrize("fields", [{"minority_income_share": None}, {"minority_interest": None},
                                    {"market_cap": 0.0}, {"market_cap": -5.0}])
def test_holding_structure_unknown_inputs_give_no_verdict(fields):
    base = dict(minority_interest=400.0, minority_income_share=0.59)
    base.update(fields)
    assert holding_structure(make_company("H", **base), CompsConfig()) is None


# --- two listed companies that report the same business ------------------------------------------

def _same_business_pair(holding_mi, holding_cap=400.0, operating_cap=1200.0):
    """HOLD and OPCO report identical revenue and EBITDA (the make_company defaults), HOLD is worth a third."""
    hold = make_company("HOLD", name="Holding SE", market_cap=holding_cap, minority_interest=holding_mi)
    opco = make_company("OPCO", name="Operating SA", market_cap=operating_cap)
    return hold, opco


def test_pair_with_identical_revenue_is_holding_and_operating_when_holder_has_minorities():
    hold, opco = _same_business_pair(holding_mi=0.10 * 400.0)       # exactly 10% of its market cap
    assert _holdings_in_table([hold, opco]) == {"HOLD": "Operating SA"}


def test_pair_with_identical_revenue_is_not_a_holding_without_enough_minorities():
    # A holding that consolidates a partly owned company must carry the other shareholders as minority
    # interest (at least 10% of its market cap). Without that, the two are not holding and asset.
    hold, opco = _same_business_pair(holding_mi=0.09 * 400.0)
    assert _holdings_in_table([hold, opco]) == {}
    hold, opco = _same_business_pair(holding_mi=None)
    assert _holdings_in_table([hold, opco]) == {}
    assert HOLDING_PAIR_MIN_NCI == 0.10


def test_make_company_clones_are_never_holdings_of_each_other():
    # Every clone reports identical revenue and EBITDA, and the same market cap, so they are "too close
    # to call" and (with 4% minorities) fail the minority test too.
    assert _holdings_in_table([make_company(t) for t in "ABC"]) == {}


def test_holding_pair_in_different_reporting_currencies_is_not_matched():
    hold, opco = _same_business_pair(holding_mi=100.0)
    opco = replace(opco, price_currency="EUR", financial_currency="EUR", estimates_currency="EUR")
    # (not converted: the two are compared in their original financial currency, which differs)
    assert _holdings_in_table([hold, opco]) == {}


# --- effects on the comps table ------------------------------------------------------------------

EV_KEYS = [s.key for s in MULTIPLE_SPECS if s.numerator == "ev"]


def _full_peer(t, **kw):
    """A peer with every metric present, so that each multiple exists."""
    base = dict(ebitda_ntm=250.0, ebit_ntm=125.0)
    base.update(kw)
    return make_company(t, **base)


def test_holding_structure_excludes_every_ev_multiple_but_not_pe():
    holder = _full_peer("H", minority_interest=500.0, minority_income_share=0.59,
                        revenue_ltm=999.0, revenue_ntm=1100.0)
    res = build_comps([_full_peer("A"), _full_peer("B"), _full_peer("C"), holder], make_company("TGT"))
    h = res.peers[3]
    assert h.holding and "holding structure" in h.holding
    for key in EV_KEYS:
        m = h.multiples[key]
        assert m.value is not None
        assert m.excluded == "holding structure" and m.mark == "†" and not m.in_stats
        assert m.display().endswith("x†")
    assert h.multiples["pe_ltm"].excluded is None and h.multiples["pe_ltm"].in_stats
    assert h.multiples["pe_ntm"].excluded is None
    assert any(f.startswith("Holding structure") and "P/E still counts" in f for f in h.flags)
    # the peer statistics ignore the holding for EV multiples and keep it for P/E
    assert res.stats["ev_ebitda_ltm"].n == 3 and res.stats["pe_ltm"].n == 4
    assert any(e.startswith("H (holding structure)") for e in res.stats["ev_ebitda_ltm"].excluded)


def test_holding_found_from_the_table_is_excluded_like_a_flagged_one():
    hold = _full_peer("HOLD", name="Holding SE", market_cap=400.0, minority_interest=100.0)
    opco = _full_peer("OPCO", name="Operating SA", market_cap=1200.0)
    other = _full_peer("OTHER", revenue_ltm=900.0, revenue_ntm=990.0)
    # (the target gets its own revenue: a clone of the peers would also look like the holding's asset)
    res = build_comps([hold, opco, other], make_company("TGT", revenue_ltm=1111.0))
    h, o = res.peers[0], res.peers[1]
    assert h.holding and "holding company of Operating SA" in h.holding
    assert o.holding is None
    assert all(h.multiples[k].excluded == "holding structure" for k in EV_KEYS)
    assert all(o.multiples[k].excluded is None for k in EV_KEYS if o.multiples[k].value is not None)


def test_ntm_basis_excludes_only_the_ev_ntm_multiples():
    odd = _full_peer("ODD", revenue_ntm=2.1 * LTM_REV, revenue_growth=0.0)
    res = build_comps([_full_peer("A"), _full_peer("B"), _full_peer("C"), odd], make_company("TGT"))
    p = res.peers[3]
    assert p.ntm_basis and "2.1x LTM revenue" in p.ntm_basis and p.holding is None
    for key in ("ev_revenue_ntm", "ev_ebitda_ntm", "ev_ebit_ntm"):
        m = p.multiples[key]
        assert m.excluded == "NTM consensus on a different basis" and m.mark == NTM_MARK == "§"
        assert not m.in_stats and m.display().endswith("x§")
    for key in ("ev_revenue_ltm", "ev_ebitda_ltm", "ev_ebit_ltm", "pe_ltm", "pe_ntm"):
        assert p.multiples[key].excluded is None, key
    assert res.stats["ev_revenue_ntm"].n == 3 and res.stats["pe_ntm"].n == 4 and res.stats["ev_ebitda_ltm"].n == 4
    assert any("P/E NTM still counts" in f for f in p.flags)


def test_ntm_basis_check_can_be_switched_off_in_the_config():
    odd = _full_peer("ODD", revenue_ntm=2.1 * LTM_REV, revenue_growth=0.0)
    res = build_comps([_full_peer("A"), odd], None, CompsConfig(ntm_basis_band=None))
    assert res.peers[1].ntm_basis is None and res.peers[1].multiples["ev_revenue_ntm"].in_stats


def test_holding_reason_comes_before_ntm_reason_on_the_same_value():
    both = _full_peer("B", minority_interest=500.0, minority_income_share=0.59,
                      revenue_ntm=2.1 * LTM_REV, revenue_growth=0.0)
    row = compute_company(both)
    assert row.holding and row.ntm_basis
    assert row.multiples["ev_revenue_ntm"].excluded == "holding structure"
    assert row.multiples["ev_revenue_ntm"].mark == "†"


def test_captive_finance_reason_comes_before_holding_reason():
    both = _full_peer("CAP", minority_interest=500.0, minority_income_share=0.59)
    row = compute_company(both, CompsConfig(ev_stats_exclusions={"CAP": "Cap Finance"}))
    assert row.multiples["ev_ebitda_ltm"].excluded == "captive finance (Cap Finance)"


def test_multiple_display_shows_the_mark_after_the_value():
    assert Multiple(12.34).display() == "12.3x"
    assert Multiple(12.34, outlier=True).display() == "12.3x*"
    assert Multiple(12.34, excluded="holding structure").display() == "12.3x†"
    assert Multiple(12.34, excluded="NTM", mark="§").display() == "12.3x§"
    assert Multiple(12.34, outlier=True, excluded="NTM", mark="§").display() == "12.3x*§"
    assert Multiple(None, "NM reason", excluded="x", mark="§").display() == "NM"


# --- implied valuation of a target whose own NTM figures are on a different basis ---------------

def _ntm_peers():
    return [_full_peer(f"P{i}", ebitda_ntm=v, ebit_ntm=v / 2, revenue_ntm=1375.0 + i)
            for i, v in enumerate([250.0, 125.0, 100.0])]


def test_implied_ev_ntm_is_nm_when_the_target_ntm_basis_differs():
    target = make_company("TGT", ebitda_ntm=200.0, ebit_ntm=100.0, revenue_ntm=2.1 * LTM_REV, revenue_growth=0.0)
    res = build_comps(_ntm_peers(), target)
    assert res.target.ntm_basis
    reason = "target's NTM consensus is on a different basis from its accounts"
    for key in ("ev_revenue_ntm", "ev_ebitda_ntm", "ev_ebit_ntm"):
        iv = res.implied[key]
        assert iv.mid is None and iv.nm_reason == reason, key
    # LTM-based and P/E multiples are unaffected, including P/E NTM
    assert res.implied["ev_ebitda_ltm"].mid is not None
    assert res.implied["pe_ntm"].mid is not None and res.implied["pe_ntm"].nm_reason is None


def test_implied_ev_ntm_still_works_when_the_target_basis_is_fine():
    target = make_company("TGT", ebitda_ntm=200.0, ebit_ntm=100.0)
    res = build_comps(_ntm_peers(), target)
    assert res.target.ntm_basis is None
    assert res.implied["ev_ebitda_ntm"].mid is not None
