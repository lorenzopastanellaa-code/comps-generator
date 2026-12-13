"""Live checks against Yahoo Finance. Skipped by default (network, rate limits).

Run with:  pytest -m live
"""

import pytest

from comps.data.fetch import fetch_company
from comps.data.fx import convert_company

pytestmark = pytest.mark.live


@pytest.mark.parametrize("ticker, ccy", [("AAPL", "USD"), ("RACE.MI", "EUR"), ("7203.T", "JPY")])
def test_live_fetch_and_convert(ticker, ccy):
    c = fetch_company(ticker)
    assert c.financial_currency == ccy
    assert c.price > 0 and c.shares_outstanding > 0
    assert c.market_cap == pytest.approx(c.price * c.shares_outstanding)
    assert c.revenue_ltm and c.revenue_ltm > 0
    assert c.ebitda_ltm and c.ebitda_ltm > c.ebit_ltm
    assert c.fiscal_year_end is not None
    u = convert_company(c, "USD")
    assert u.fx.reporting_currency == "USD"
    assert u.market_cap > 0
