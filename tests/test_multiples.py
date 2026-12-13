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
def test_missing_balance_sheet_item_is_zero_and_flagged(field, label, ev):
    b = build_ev(make_company(**{field: None}))
    assert b.enterprise_value == ev
    assert any(label in f and "assumed 0" in f for f in b.flags)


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
