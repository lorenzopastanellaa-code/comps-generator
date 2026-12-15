"""Normalization of raw provider data into CompanyData (offline, synthetic data)."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from comps.data.fetch import (
    DataFetchError,
    RawCompanyData,
    YFinanceProvider,
    build_ntm,
    normalize_yfinance,
    ntm_weights,
)
from tests.conftest import QUARTERS, estimates, frame, make_raw


# --- LTM ------------------------------------------------------------------------------------

def test_ltm_is_sum_of_last_four_quarters(raw):
    c = normalize_yfinance(raw)
    assert c.revenue_ltm == 130 + 120 + 110 + 100          # oldest (2025-09) quarter excluded
    assert c.ebit_ltm == 30 + 25 + 20 + 15
    assert c.net_income_ltm == 20 + 18 + 16 + 14
    assert c.ltm_period_end == date(2026, 9, 30)
    assert "4 quarters" in c.ltm_basis


def test_revenue_prefers_gross_profit_plus_cogs_over_operating_revenue(raw):
    # Operating Revenue (125+115+105+95=440) understates; GP + COGS = 460.
    assert normalize_yfinance(raw).revenue_ltm == 460


def test_revenue_uses_total_revenue_row_when_present():
    q = make_raw().frames["q_income"].copy()
    q.loc["Total Revenue"] = [1, 1, 1, 1, 1]
    c = normalize_yfinance(make_raw(frames={"q_income": q}))
    assert c.revenue_ltm == 4


def test_ebit_is_operating_income_not_provider_ebit(raw):
    assert normalize_yfinance(raw).ebit_ltm == 90  # provider "EBIT" row (99 x 4) ignored


def test_ebitda_is_ebit_plus_cash_flow_d_and_a(raw):
    c = normalize_yfinance(raw)
    assert c.d_and_a_ltm == 24                      # cash-flow D&A (6 x 4), not income-stmt (5 x 4)
    assert c.ebitda_ltm == 90 + 24


def test_d_and_a_falls_back_to_income_statement():
    c = normalize_yfinance(make_raw(frames={"q_cashflow": None}))
    assert c.d_and_a_ltm == 20
    assert c.ebitda_ltm == 110


def test_ltm_falls_back_to_annual_when_a_quarter_is_missing():
    q = make_raw().frames["q_income"].drop(columns=[QUARTERS[1]])   # gap between Sep-26 and Mar-26
    c = normalize_yfinance(make_raw(frames={"q_income": q}))
    assert c.revenue_ltm == 400
    assert c.ebit_ltm == 60
    assert c.ebitda_ltm == 80
    assert c.ltm_period_end == date(2025, 12, 31)
    assert any("latest fiscal year" in w for w in c.warnings)
    assert any("stale" in w for w in c.warnings)               # Dec-25 data vs Dec-26 price date


def test_ltm_item_missing_in_one_quarter_is_none_not_partial_sum():
    q = make_raw().frames["q_income"].copy()
    q.loc["Net Income Common Stockholders", QUARTERS[2]] = np.nan
    c = normalize_yfinance(make_raw(frames={"q_income": q}))
    assert c.net_income_ltm is None
    assert c.revenue_ltm == 460
    assert any("net income missing" in w for w in c.warnings)


def test_no_income_statement_gives_none_and_warning():
    c = normalize_yfinance(make_raw(frames={"q_income": None, "a_income": None}))
    assert c.revenue_ltm is None and c.ebitda_ltm is None and c.ebit_ltm is None
    assert any("No income statement" in w for w in c.warnings)


# --- Balance sheet ------------------------------------------------------------------------------

def test_balance_sheet_uses_latest_quarter(raw):
    c = normalize_yfinance(raw)
    assert c.balance_sheet_date == date(2026, 9, 30)
    assert c.total_debt == 500
    assert c.lease_liabilities == 50
    assert c.cash_and_equivalents == 200
    assert c.short_term_investments == 30
    assert c.cash == 230
    assert c.minority_interest == 15
    assert c.preferred_equity is None


def test_cash_rebuilt_from_components_when_total_missing():
    b = make_raw().frames["q_balance"].drop(index=["Cash Cash Equivalents And Short Term Investments"])
    c = normalize_yfinance(make_raw(frames={"q_balance": b}))
    assert c.cash == 230


def test_missing_minority_interest_is_missing_with_warning():
    b = make_raw().frames["q_balance"].drop(index=["Minority Interest"])
    c = normalize_yfinance(make_raw(frames={"q_balance": b}))
    assert c.minority_interest is None
    assert any("Minority interest not reported" in w for w in c.warnings)


def test_debt_rebuilt_from_current_plus_long_term_when_total_missing():
    b = make_raw().frames["q_balance"].drop(index=["Total Debt"])
    b.loc["Current Debt And Capital Lease Obligation"] = [100] * 5
    b.loc["Long Term Debt And Capital Lease Obligation"] = [300] * 5
    c = normalize_yfinance(make_raw(frames={"q_balance": b}))
    assert c.total_debt == 400


def test_debt_above_market_cap_is_flagged():
    b = make_raw().frames["q_balance"].copy()
    b.loc["Total Debt"] = [5000] * 5
    c = normalize_yfinance(make_raw(frames={"q_balance": b}))
    assert any("captive finance" in w for w in c.warnings)


# --- Market data ------------------------------------------------------------------------------

def test_market_cap_is_price_times_shares(raw):
    c = normalize_yfinance(raw)
    assert c.market_cap == 20.0 * 100.0
    assert c.provider_market_cap == 2000.0
    assert not any("market cap differs" in w for w in c.warnings)


def test_market_cap_mismatch_vs_provider_is_flagged():
    c = normalize_yfinance(make_raw(info={"marketCap": 4000.0}))
    assert any("market cap differs" in w for w in c.warnings)


def test_pence_quoted_price_converted_to_pounds():
    c = normalize_yfinance(make_raw(info={"currency": "GBp", "financialCurrency": "USD",
                                          "currentPrice": 1250.0, "marketCap": 1250.0}))
    assert c.price_currency == "GBP"
    assert c.price == pytest.approx(12.50)
    assert c.market_cap == pytest.approx(1250.0)       # 12.50 GBP x 100 shares
    assert c.financial_currency == "USD"
    assert any("financials are reported in USD" in w for w in c.warnings)


def test_shares_fall_back_to_balance_sheet():
    raw = make_raw()
    raw.info.pop("sharesOutstanding")
    raw.frames["q_balance"].loc["Ordinary Shares Number"] = [90] * 5
    c = normalize_yfinance(raw)
    assert c.shares_outstanding == 90
    assert any("balance sheet" in w for w in c.warnings)


def test_missing_price_raises():
    raw = make_raw()
    raw.info.pop("currentPrice")
    with pytest.raises(DataFetchError):
        normalize_yfinance(raw)


# --- Dates --------------------------------------------------------------------------------------

def test_dates_and_fiscal_year_end(raw):
    c = normalize_yfinance(raw)
    assert c.data_date == date(2026, 12, 11)
    assert c.fiscal_year_end == "December"
    assert c.last_fiscal_year_end == date(2025, 12, 31)


# --- NTM ----------------------------------------------------------------------------------------

def test_ntm_weights():
    assert ntm_weights(date(2026, 12, 31), date(2026, 12, 31)) == (0.0, 1.0)
    w0, w1 = ntm_weights(date(2027, 3, 31), date(2026, 9, 30))   # 182 days left in FY0
    assert w0 == pytest.approx(182 / 365)
    assert w0 + w1 == pytest.approx(1.0)
    assert ntm_weights(date(2028, 1, 1), date(2026, 1, 1)) == (1.0, 0.0)   # clamped


def test_ntm_is_time_weighted_blend():
    # FY0 ends 2027-03-31; data date 2026-12-31 -> 90 days left -> w0 = 90/365
    n = build_ntm(estimates(500, 600), estimates(2.0, 3.0), date(2027, 3, 31), date(2026, 12, 31))
    w0 = 90 / 365
    assert n.revenue == pytest.approx(w0 * 500 + (1 - w0) * 600)
    assert n.eps == pytest.approx(w0 * 2.0 + (1 - w0) * 3.0)
    assert n.currency == "EUR"


def test_ntm_handles_numpy_integers():
    # Yahoo returns revenue estimates as numpy int64: must not be treated as missing
    n = build_ntm(estimates(np.int64(500), np.int64(600)), None, date(2027, 6, 30), date(2026, 12, 31))
    assert n.revenue is not None


def test_ntm_missing_next_year_gives_none():
    est = pd.DataFrame({"avg": [500.0], "numberOfAnalysts": [5], "currency": ["EUR"]}, index=["0y"])
    n = build_ntm(est, None, date(2027, 6, 30), date(2026, 12, 31))
    assert n.revenue is None
    assert any("revenue consensus not available" in w for w in n.warnings)


def test_ntm_in_company_data(raw):
    c = normalize_yfinance(raw)
    w0 = 20 / 365   # 2026-12-11 -> 2026-12-31
    assert c.revenue_ntm == pytest.approx(w0 * 500 + (1 - w0) * 600)
    assert c.eps_ntm == pytest.approx(w0 * 2 + (1 - w0) * 3)
    assert c.net_income_ntm == pytest.approx(c.eps_ntm * 100)
    assert c.ebitda_ntm is None and c.ebit_ntm is None
    assert c.estimates_currency == "EUR"


def test_no_estimates():
    c = normalize_yfinance(make_raw(frames={"revenue_estimate": None, "earnings_estimate": None}))
    assert c.revenue_ntm is None and c.eps_ntm is None and c.net_income_ntm is None
    assert c.estimates_currency is None


# --- Provider + cache ---------------------------------------------------------------------------

def test_raw_round_trips_through_json(raw):
    back = RawCompanyData.from_json(raw.to_json())
    assert normalize_yfinance(back) == normalize_yfinance(raw)


def test_provider_uses_cache_and_does_not_download_twice(cache, raw, monkeypatch):
    calls = []

    def fake_download(self, ticker):
        calls.append(ticker)
        return raw

    monkeypatch.setattr(YFinanceProvider, "_download", fake_download)
    p = YFinanceProvider(cache=cache)
    first = p.fetch("test.mi")
    second = p.fetch("TEST.MI")
    assert calls == ["TEST.MI"]
    assert first == second
    p.fetch("TEST.MI", refresh=True)
    assert len(calls) == 2


# --- Phase 4 data fixes ------------------------------------------------------------------------

def test_incomplete_latest_balance_sheet_is_skipped():
    # Honda-style: latest quarter has cash but no debt -> use the latest period with both
    b = make_raw().frames["q_balance"].copy()
    b.loc["Total Debt", QUARTERS[0]] = np.nan
    c = normalize_yfinance(make_raw(frames={"q_balance": b}))
    assert c.balance_sheet_date == date(2026, 6, 30)
    assert c.total_debt == 510 and c.cash == 220            # both from Jun-26, never mixed
    assert any("incomplete" in w for w in c.warnings)


def test_debt_free_company_still_uses_latest_balance_sheet():
    b = make_raw().frames["q_balance"].drop(index=["Total Debt"])
    c = normalize_yfinance(make_raw(frames={"q_balance": b}))
    assert c.balance_sheet_date == date(2026, 9, 30)
    assert c.total_debt is None
    assert any("Total debt not reported" in w for w in c.warnings)


def test_one_missing_quarter_of_d_and_a_is_estimated():
    # GM-style: cash flow statement lags one quarter, income statement has no D&A for it either
    cf = make_raw().frames["q_cashflow"].copy()
    cf.loc["Depreciation And Amortization", QUARTERS[0]] = np.nan
    q = make_raw().frames["q_income"].copy()
    q.loc["Reconciled Depreciation", QUARTERS[0]] = np.nan
    c = normalize_yfinance(make_raw(frames={"q_cashflow": cf, "q_income": q}))
    assert c.d_and_a_ltm == pytest.approx(6 * 3 + 6)         # 3 known quarters + their average
    assert c.ebitda_ltm == pytest.approx(90 + 24)
    assert any("estimated as the average" in w for w in c.warnings)


def test_d_and_a_merged_per_quarter_from_both_statements():
    cf = make_raw().frames["q_cashflow"].copy()
    cf.loc["Depreciation And Amortization", QUARTERS[0]] = np.nan   # income statement has 5 for it
    c = normalize_yfinance(make_raw(frames={"q_cashflow": cf}))
    assert c.d_and_a_ltm == 6 * 3 + 5
    assert not any("estimated" in w for w in c.warnings)


def test_two_missing_quarters_of_d_and_a_gives_no_ebitda():
    cf = make_raw().frames["q_cashflow"].copy()
    cf.loc["Depreciation And Amortization", [QUARTERS[0], QUARTERS[1]]] = np.nan
    q = make_raw().frames["q_income"].drop(index=["Reconciled Depreciation"])
    c = normalize_yfinance(make_raw(frames={"q_cashflow": cf, "q_income": q}))
    assert c.ebitda_ltm is None


def test_multi_class_company_uses_total_shares():
    # Alphabet-style: listed class 100, all classes 210; provider market cap reflects all classes
    c = normalize_yfinance(make_raw(info={"sharesOutstanding": 100.0, "impliedSharesOutstanding": 210.0,
                                          "marketCap": 4200.0}))
    assert c.shares_outstanding == 210
    assert c.market_cap == 20.0 * 210
    assert any("Multiple share classes" in w for w in c.warnings)
    assert not any("market cap differs" in w for w in c.warnings)


def test_single_class_company_ignores_tiny_share_count_differences():
    c = normalize_yfinance(make_raw(info={"sharesOutstanding": 100.0, "impliedSharesOutstanding": 102.0}))
    assert c.shares_outstanding == 100


# --- Year-to-date (cumulative) quarters --------------------------------------------------------
# Some Japanese filers (March year-end) report Q3 as nine months to date. Summing that as a
# single quarter inflated Konami's LTM revenue by 39%. The annual statement is the anchor.

_MARCH_Q = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
_MARCH_Y = pd.to_datetime(["2026-03-31", "2025-03-31"])


def _march_fy_raw(q_rev: list[float], q_ebit: list[float]) -> RawCompanyData:
    q_income = frame({"Total Revenue": q_rev, "Operating Income": q_ebit,
                      "Net Income Common Stockholders": [v / 2 for v in q_ebit]}, _MARCH_Q)
    q_cf = frame({"Depreciation And Amortization": [5, 5, 5, 5, 5]}, _MARCH_Q)
    a_income = frame({"Total Revenue": [400, 360], "Operating Income": [80, 70],
                      "Net Income Common Stockholders": [40, 35]}, _MARCH_Y)
    a_cf = frame({"Depreciation And Amortization": [20, 18]}, _MARCH_Y)
    return make_raw(frames={"q_income": q_income, "q_cashflow": q_cf, "a_income": a_income,
                            "a_cashflow": a_cf, "q_balance": None, "a_balance": None})


def test_nine_month_ytd_quarter_is_not_summed_as_a_quarter():
    # FY to Mar-26 = 400: Q4 = 100, Q3 column holds 9M = 300 (Q1+Q2+Q3), Sep-25 = 100 standalone.
    raw = _march_fy_raw([110, 105, 100, 300, 100], [22, 21, 20, 60, 20])
    c = normalize_yfinance(raw)
    assert c.revenue_ltm == 400                      # the fiscal year, not 110+105+100+300 = 615
    assert c.ebit_ltm == 80
    assert c.ltm_period_end == date(2026, 3, 31)
    assert any("year-to-date" in w for w in c.warnings)


def test_standalone_quarters_in_a_march_year_are_still_summed():
    # Same company, but Q3 is a true standalone quarter (Q1 + Q2 + Q3 + Q4 = 400 with Q1 = Q2 = 100).
    raw = _march_fy_raw([110, 105, 100, 100, 100], [22, 21, 20, 20, 20])
    c = normalize_yfinance(raw)
    assert c.revenue_ltm == 110 + 105 + 100 + 100
    assert "4 quarters" in c.ltm_basis
    assert not any("year-to-date" in w for w in c.warnings)


# --- Year-to-date detection: the identity must not fire on honest companies --------------------

def _ytd_raw(q_rev, q_dates, a_rev, a_dates):
    q_income = frame({"Total Revenue": q_rev, "Operating Income": [v / 5 for v in q_rev]},
                     pd.to_datetime(q_dates))
    q_cf = frame({"Depreciation And Amortization": [1] * len(q_rev)}, pd.to_datetime(q_dates))
    a_income = frame({"Total Revenue": a_rev, "Operating Income": [v / 5 for v in a_rev]},
                     pd.to_datetime(a_dates))
    a_cf = frame({"Depreciation And Amortization": [4] * len(a_rev)}, pd.to_datetime(a_dates))
    return make_raw(frames={"q_income": q_income, "q_cashflow": q_cf, "a_income": a_income,
                            "a_cashflow": a_cf, "q_balance": None, "a_balance": None})


def test_ramp_up_company_is_not_mistaken_for_year_to_date():
    # Revenue ramp-up: H1 is tiny, Q3 = 190 and Q4 = 205 add up to the year (400) without any
    # cumulation: the Q3 column is not out of line with Q4.
    raw = _march_fy_raw([110, 105, 205, 190, 3], [22, 21, 41, 38, 1])
    c = normalize_yfinance(raw)
    assert c.revenue_ltm == 110 + 105 + 205 + 190
    assert "4 quarters" in c.ltm_basis
    assert not any("year-to-date" in w for w in c.warnings)


def test_strongly_seasonal_q4_is_not_year_to_date():
    raw = _march_fy_raw([110, 105, 250, 60, 45], [22, 21, 50, 12, 9])
    c = normalize_yfinance(raw)
    assert c.revenue_ltm == 110 + 105 + 250 + 60
    assert not any("year-to-date" in w for w in c.warnings)


def test_stub_year_after_a_fiscal_year_change_is_not_year_to_date():
    # The company moved its year-end from December to September: the "year" to Sep-25 is a
    # nine-month stub (300) that three real quarters (150 + 50 + 100) add up to.
    raw = _ytd_raw([110, 100, 50, 150, 100],
                   ["2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31"],
                   [300, 400], ["2025-09-30", "2024-12-31"])
    c = normalize_yfinance(raw)
    assert c.revenue_ltm == 110 + 100 + 50 + 150     # four real quarters, not the nine-month stub
    assert c.revenue_ltm != 300
    assert "4 quarters" in c.ltm_basis
    assert not any("year-to-date" in w for w in c.warnings)


def test_year_to_date_match_only_in_an_old_year_is_ignored():
    # FY to Mar-25 had a nine-month Dec-24 column (260 + 100 = 360), the latest year is clean.
    raw = _ytd_raw([110, 105, 100, 100, 100, 100, 100, 260],
                   ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30",
                    "2025-06-30", "2025-03-31", "2024-12-31"],
                   [400, 360, 300], ["2026-03-31", "2025-03-31", "2024-03-31"])
    c = normalize_yfinance(raw)
    assert c.revenue_ltm == 110 + 105 + 100 + 100
    assert not any("year-to-date" in w for w in c.warnings)


def test_year_to_date_detection_still_needs_the_arithmetic_identity():
    # Konami-like column that is out of line but where nothing adds up to the year: not flagged.
    raw = _march_fy_raw([110, 105, 100, 300, 100], [22, 21, 20, 60, 20])
    raw.frames["a_income"] = frame({"Total Revenue": [900, 360], "Operating Income": [80, 70],
                                    "Net Income Common Stockholders": [40, 35]}, _MARCH_Y)
    assert not any("year-to-date" in w for w in normalize_yfinance(raw).warnings)


# --- Flags for distorted LTM profit (flag only, numbers untouched) -----------------------------

def _one_off_raw(op_income):
    q = make_raw().frames["q_income"].copy()
    q.loc["Operating Income"] = op_income
    return make_raw(frames={"q_income": q})


def test_operating_income_above_gross_profit_is_flagged_but_not_corrected():
    c = normalize_yfinance(_one_off_raw([30, 25, 20, 150, 10]))   # Dec-2025 quarter: 150 > GP 45
    assert any("Operating income exceeds gross profit in the quarter ending Dec-2025" in w
               and "one-off" in w for w in c.warnings)
    assert c.ebit_ltm == 30 + 25 + 20 + 150                       # as reported, no adjustment


def test_operating_income_below_gross_profit_is_not_flagged(raw):
    assert not any("exceeds gross profit" in w for w in normalize_yfinance(raw).warnings)


def test_one_off_flag_ignores_quarters_outside_ltm_and_rounding_noise():
    # Sep-2025 (the fifth quarter) is outside the four LTM quarters; +1 on revenue 130 is noise.
    c = normalize_yfinance(_one_off_raw([61, 25, 20, 15, 400]))
    assert [w for w in c.warnings if "exceeds gross profit" in w] == []


def test_one_off_flag_needs_reported_gross_profit():
    q = make_raw().frames["q_income"].drop(index=["Gross Profit", "Cost Of Revenue"])
    q.loc["Total Revenue"] = [130, 120, 110, 100, 90]
    c = normalize_yfinance(make_raw(frames={"q_income": q}))
    assert not any("exceeds gross profit" in w for w in c.warnings)


def test_ebitda_margin_far_from_provider_margin_is_flagged():
    # Default company: LTM EBITDA 114 on revenue 460 = 25%; the provider says 50%.
    c = normalize_yfinance(make_raw(info={"ebitdaMargins": 0.50}))
    msg = [w for w in c.warnings if w.startswith("LTM EBITDA margin")]
    assert len(msg) == 1 and "(25%)" in msg[0] and "(50%)" in msg[0] and "25 points" in msg[0]
    assert c.ebitda_ltm == 114                                    # untouched


def test_ebitda_margin_close_to_provider_margin_is_not_flagged():
    c = normalize_yfinance(make_raw(info={"ebitdaMargins": 0.30}))
    assert not any(w.startswith("LTM EBITDA margin") for w in c.warnings)


@pytest.mark.parametrize("provider_margin", [None, 0, 0.0, float("nan")])
def test_ebitda_margin_flag_needs_a_provider_margin(provider_margin):
    c = normalize_yfinance(make_raw(info={"ebitdaMargins": provider_margin}))
    assert not any(w.startswith("LTM EBITDA margin") for w in c.warnings)


def test_ebitda_margin_flag_skipped_when_company_has_no_ebitda():
    cf = make_raw().frames["q_cashflow"].drop(index="Depreciation And Amortization")
    q = make_raw().frames["q_income"].drop(index="Reconciled Depreciation")
    c = normalize_yfinance(make_raw(info={"ebitdaMargins": 0.9}, frames={"q_cashflow": cf, "q_income": q}))
    assert c.ebitda_ltm is None
    assert not any(w.startswith("LTM EBITDA margin") for w in c.warnings)


# --- Ownership context (D-065) and growth context (D-066) -------------------------------------

from comps.data.fetch import minority_income_share, ownership_fields, screening_from_info  # noqa: E402
from tests.conftest import YEARS  # noqa: E402

_Y25, _Y24 = YEARS[0], YEARS[1]


def _nci_frame(total, minorities):
    """Annual income statement with the two rows the minority-share rule reads (2025 first, 2024 second)."""
    return pd.DataFrame(
        {_Y25: [total[0], minorities[0]], _Y24: [total[1], minorities[1]]},
        index=["Net Income Including Noncontrolling Interests", "Minority Interests"],
    )


def test_insiders_held_is_taken_when_between_zero_and_one():
    assert ownership_fields({"heldPercentInsiders": 0.62})["insiders_held"] == 0.62
    assert ownership_fields({"heldPercentInsiders": 0.0})["insiders_held"] == 0.0     # 0% is a real value
    assert ownership_fields({"heldPercentInsiders": 1.0})["insiders_held"] == 1.0


@pytest.mark.parametrize("bad", [None, -0.1, 1.5, 62, float("nan"), "0.6", True])
def test_insiders_held_outside_zero_one_or_not_a_number_is_none(bad):
    # 62 would be a percentage in the wrong unit; reading it as 6200% would link everything.
    # (True is a bool, not a share.)
    got = ownership_fields({"heldPercentInsiders": bad})["insiders_held"]
    assert got is None


def test_ownership_fields_read_the_parent_from_the_description():
    info = {"longBusinessSummary": "Maruti Suzuki India Limited makes cars. "
                                   "It operates as a subsidiary of Suzuki Motor Corporation."}
    assert ownership_fields(info)["parent_name"] == "Suzuki Motor Corporation"
    assert ownership_fields({})["parent_name"] is None


def test_minority_share_normal_year():
    # Consolidated net income 100, minorities' deduction -59 -> 59% belongs to minority shareholders.
    assert minority_income_share(_nci_frame([100.0, 90.0], [-59.0, -50.0])) == pytest.approx(0.59)


def test_minority_share_uses_the_latest_year():
    assert minority_income_share(_nci_frame([100.0, 100.0], [-10.0, -90.0])) == pytest.approx(0.10)


def test_minority_share_loss_making_year_is_none():
    # A share of a loss says nothing: no number, not an old year's number.
    assert minority_income_share(_nci_frame([-20.0, 90.0], [5.0, -50.0])) is None
    assert minority_income_share(_nci_frame([0.0, 90.0], [0.0, -50.0])) is None


def test_minority_share_missing_rows_is_none():
    assert minority_income_share(None) is None
    only_total = pd.DataFrame({_Y25: [100.0]}, index=["Net Income Including Noncontrolling Interests"])
    only_minor = pd.DataFrame({_Y25: [-5.0]}, index=["Minority Interests"])
    assert minority_income_share(only_total) is None
    assert minority_income_share(only_minor) is None


def test_minority_share_is_clamped_to_zero_one():
    assert minority_income_share(_nci_frame([100.0, 100.0], [-150.0, 0.0])) == 1.0    # more than all of it
    assert minority_income_share(_nci_frame([100.0, 100.0], [+20.0, 0.0])) == 0.0     # positive = no deduction


def test_minority_share_uses_latest_year_that_has_both_rows():
    # 2025 has the total but no minority figure; 2024 has both -> the 2024 share (40%) is used.
    df = pd.DataFrame({_Y25: [100.0, np.nan], _Y24: [100.0, -40.0]},
                      index=["Net Income Including Noncontrolling Interests", "Minority Interests"])
    assert minority_income_share(df) == pytest.approx(0.40)


def test_normalize_fills_the_context_fields():
    a_income = make_raw().frames["a_income"].copy()
    a_income.loc["Net Income Including Noncontrolling Interests"] = [100.0, 90.0]
    a_income.loc["Minority Interests"] = [-59.0, -50.0]
    raw = make_raw(frames={"a_income": a_income},
                   info={"revenueGrowth": 0.12, "heldPercentInsiders": 0.62,
                         "longBusinessSummary": "Test Co operates as a subsidiary of Big Parent SE."})
    c = normalize_yfinance(raw)
    assert c.revenue_growth == pytest.approx(0.12)
    assert c.insiders_held == pytest.approx(0.62)
    assert c.parent_name == "Big Parent SE"
    assert c.minority_income_share == pytest.approx(0.59)


def test_normalize_leaves_context_fields_empty_when_provider_has_none(raw):
    c = normalize_yfinance(raw)
    assert c.revenue_growth is None and c.insiders_held is None
    assert c.parent_name is None and c.minority_income_share is None


def test_normalize_ignores_a_nan_revenue_growth():
    assert normalize_yfinance(make_raw(info={"revenueGrowth": float("nan")})).revenue_growth is None


def test_screening_fills_the_ownership_and_revenue_fields():
    info = {"currency": "INR", "financialCurrency": "INR", "marketCap": 5.0e12, "longName": "Hindustan Unilever",
            "totalRevenue": 6.0e11, "ebitda": 1.4e11, "ebitdaMargins": 0.23, "heldPercentInsiders": 0.62,
            "longBusinessSummary": "It operates as a subsidiary of Unilever PLC."}
    s = screening_from_info("HINDUNILVR.NS", info)
    assert s.insiders_held == 0.62
    assert s.parent_name == "Unilever PLC"
    assert s.revenue == 6.0e11 and s.ebitda == 1.4e11
    assert s.financial_currency == "INR"


def test_screening_financial_currency_falls_back_to_trading_currency_and_normalizes_pence():
    s = screening_from_info("X.L", {"currency": "GBp", "marketCap": 1e9})
    assert s.financial_currency == "GBP"
    s = screening_from_info("X.L", {"currency": "GBp", "financialCurrency": "USD", "marketCap": 1e9})
    assert s.financial_currency == "USD"


def test_screening_ownership_fields_default_to_none():
    s = screening_from_info("X", {"currency": "USD", "marketCap": 1e9})
    assert (s.insiders_held, s.parent_name, s.revenue, s.ebitda) == (None, None, None, None)


def test_download_time_is_not_a_price_date(raw):
    raw.info.pop("regularMarketTime")
    with pytest.raises(DataFetchError, match="price date"):
        normalize_yfinance(raw)


@pytest.mark.parametrize("field", ["sharesOutstanding", "currentPrice"])
def test_nonpositive_market_inputs_are_unavailable(raw, field):
    raw.info[field] = 0
    with pytest.raises(DataFetchError):
        normalize_yfinance(raw)
