"""FX conversion (offline: rates come from a stubbed history function)."""

from datetime import date

import pandas as pd
import pytest

from comps.data.fetch import normalize_yfinance
from comps.data.fx import (
    FxError,
    FxQuote,
    YFinanceFxProvider,
    convert_company,
    get_fx_rate,
    normalize_currency,
)
from tests.conftest import make_raw


class StubFx:
    """Fixed rates: quote units per 1 base unit."""

    name = "stub"
    RATES = {("EUR", "USD"): 1.10, ("GBP", "USD"): 1.25, ("JPY", "USD"): 0.0065}

    def rate(self, base, quote, as_of):
        if base == quote:
            return FxQuote(base, quote, 1.0, as_of, "identity")
        return FxQuote(base, quote, self.RATES[(base, quote)], as_of, self.name)


def history_stub(series_by_symbol):
    def fn(symbol, start, end):
        s = series_by_symbol.get(symbol)
        return None if s is None else pd.Series(s)
    return fn


# --- currency codes -----------------------------------------------------------------------------

@pytest.mark.parametrize("code, expected", [
    ("GBp", ("GBP", 0.01)), ("GBX", ("GBP", 0.01)), ("ZAc", ("ZAR", 0.01)), ("ILA", ("ILS", 0.01)),
    ("GBP", ("GBP", 1.0)), ("usd", ("USD", 1.0)), ("EUR", ("EUR", 1.0)),
])
def test_normalize_currency(code, expected):
    assert normalize_currency(code) == expected


def test_same_currency_is_identity():
    q = get_fx_rate("USD", "USD", date(2026, 12, 11), StubFx())
    assert q.rate == 1.0


def test_minor_unit_rate():
    # 1 penny = 0.01 GBP = 0.0125 USD
    assert get_fx_rate("GBp", "USD", date(2026, 12, 11), StubFx()).rate == pytest.approx(0.0125)
    assert get_fx_rate("GBp", "GBP", date(2026, 12, 11), StubFx()).rate == pytest.approx(0.01)


# --- yfinance FX provider logic -----------------------------------------------------------------

def test_uses_last_close_on_or_before_as_of(cache):
    hist = {"EURUSD=X": {date(2026, 12, 10): 1.08, date(2026, 12, 11): 1.09, date(2026, 12, 14): 1.20}}
    p = YFinanceFxProvider(cache, history_fn=history_stub(hist))
    q = p.rate("EUR", "USD", date(2026, 12, 13))        # Sunday -> Friday's close
    assert q.rate == 1.09
    assert q.rate_date == date(2026, 12, 11)


def test_inverse_pair_used_when_direct_missing(cache):
    p = YFinanceFxProvider(cache, history_fn=history_stub({"USDCHF=X": {date(2026, 12, 11): 0.80}}))
    assert p.rate("CHF", "USD", date(2026, 12, 11)).rate == pytest.approx(1.25)


def test_cross_via_usd(cache):
    hist = {"SEKUSD=X": {date(2026, 12, 11): 0.10}, "USDJPY=X": {date(2026, 12, 11): 150.0}}
    p = YFinanceFxProvider(cache, history_fn=history_stub(hist))
    assert p.rate("SEK", "JPY", date(2026, 12, 11)).rate == pytest.approx(15.0)


def test_missing_rate_raises(cache):
    p = YFinanceFxProvider(cache, history_fn=history_stub({}))
    with pytest.raises(FxError):
        p.rate("XXX", "USD", date(2026, 12, 11))


def test_rates_are_cached(cache):
    calls = []

    def fn(symbol, start, end):
        calls.append(symbol)
        return pd.Series({date(2026, 12, 11): 1.09})

    p = YFinanceFxProvider(cache, history_fn=fn)
    p.rate("EUR", "USD", date(2026, 12, 11))
    p.rate("EUR", "USD", date(2026, 12, 11))
    assert calls == ["EURUSD=X"]


# --- converting a company -----------------------------------------------------------------------

def test_convert_company_scales_every_monetary_field():
    c = normalize_yfinance(make_raw())                   # EUR company
    u = convert_company(c, "USD", date(2026, 12, 11), StubFx())
    r = 1.10
    assert u.price == pytest.approx(c.price * r)
    assert u.market_cap == pytest.approx(c.market_cap * r)
    for f in ("total_debt", "cash", "minority_interest", "revenue_ltm", "ebitda_ltm",
              "ebit_ltm", "net_income_ltm", "revenue_ntm", "eps_ntm", "net_income_ntm"):
        assert getattr(u, f) == pytest.approx(getattr(c, f) * r), f
    assert u.shares_outstanding == c.shares_outstanding  # not monetary
    assert u.price_currency == u.financial_currency == u.estimates_currency == "USD"
    assert u.fx.original_price_currency == "EUR"
    assert u.fx.rate_financials == 1.10
    assert u.fx.fx_date == date(2026, 12, 11)


def test_convert_keeps_multiples_unchanged_when_single_currency():
    c = normalize_yfinance(make_raw())
    u = convert_company(c, "USD", date(2026, 12, 11), StubFx())
    assert u.market_cap / u.revenue_ltm == pytest.approx(c.market_cap / c.revenue_ltm)


def test_convert_mixed_currency_company():
    # HSBC-style: price in pence, financials in USD
    c = normalize_yfinance(make_raw(info={"currency": "GBp", "financialCurrency": "USD",
                                          "currentPrice": 1000.0, "marketCap": 1000.0}))
    u = convert_company(c, "USD", date(2026, 12, 11), StubFx())
    assert u.price == pytest.approx(10.0 * 1.25)          # 1000p = 10 GBP = 12.5 USD
    assert u.revenue_ltm == pytest.approx(c.revenue_ltm)  # already USD
    assert u.fx.rate_price == 1.25 and u.fx.rate_financials == 1.0


def test_none_values_stay_none():
    c = normalize_yfinance(make_raw(frames={"revenue_estimate": None, "earnings_estimate": None}))
    u = convert_company(c, "USD", date(2026, 12, 11), StubFx())
    assert u.revenue_ntm is None and u.fx.rate_estimates is None


def test_cannot_convert_twice():
    u = convert_company(normalize_yfinance(make_raw()), "USD", date(2026, 12, 11), StubFx())
    with pytest.raises(ValueError):
        convert_company(u, "USD", date(2026, 12, 11), StubFx())
