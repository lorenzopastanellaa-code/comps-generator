"""Live checks against Yahoo Finance. Skipped by default (network, rate limits).

Run with:  pytest -m live
"""

import pytest

from comps.data.cache import Cache
from comps.data.fetch import YFinanceProvider, fetch_company
from comps.data.fx import YFinanceFxProvider, convert_company

pytestmark = pytest.mark.live


@pytest.mark.parametrize("ticker, ccy", [("AAPL", "USD"), ("RACE.MI", "EUR"), ("7203.T", "JPY"), ("NESN.SW", "CHF")])
def test_live_fetch_and_convert(ticker, ccy, tmp_path):
    cache = Cache(tmp_path / "smoke.sqlite")
    c = fetch_company(ticker, provider=YFinanceProvider(cache), refresh=True)
    assert c.financial_currency == ccy
    assert c.price > 0 and c.shares_outstanding > 0
    assert c.market_cap == pytest.approx(c.price * c.shares_outstanding)
    assert c.revenue_ltm and c.revenue_ltm > 0
    assert c.ebitda_ltm and c.ebitda_ltm > c.ebit_ltm
    assert c.fiscal_year_end is not None
    u = convert_company(c, "USD", provider=YFinanceFxProvider(cache))
    assert u.fx.reporting_currency == "USD"
    assert u.market_cap > 0


# --- Phase 6: end to end on five regions --------------------------------------------------------

import math  # noqa: E402

from comps.calc.multiples import MULTIPLE_SPECS  # noqa: E402
from comps.output.excel import CP, MULT_COLS, export_comps  # noqa: E402
from comps.pipeline import run_comps  # noqa: E402
from tests.test_excel import Book  # noqa: E402

REGIONS = [
    ("AAPL", "USD"),        # North America
    ("RACE.MI", "EUR"),     # Europe
    ("7203.T", "JPY"),      # Japan
    ("0700.HK", "HKD"),     # Greater China (financials reported in CNY)
    ("BHP.AX", "AUD"),      # Australia (financials reported in USD)
]


@pytest.mark.parametrize("ticker, local_ccy", REGIONS)
def test_live_end_to_end(ticker, local_ccy, tmp_path):
    run = run_comps(ticker, max_peers=6)
    res = run.result
    assert res.target.company.fx.original_price_currency == local_ccy
    assert len(res.peers) >= 3
    assert {cc.bridge.currency for cc in [res.target, *res.peers]} == {"USD"}
    assert res.stats["ev_revenue_ltm"].n >= 3

    path = export_comps(res, tmp_path / f"{ticker}.xlsx", run.selection, run.failures)
    book = Book(path)
    errors = [k for k, c in book.sol.items()
              if hasattr(c, "value") and any(str(e).startswith("#") for e in getattr(c.value, "flat", [c.value]))]
    assert errors == []
    rows = book.rows("Comps", "B")
    for cc in [*res.peers, res.target]:
        r = rows[cc.ticker][0]
        ev = book.value("Comps", f"{CP['ev']}{r}")
        assert ev == "NM" if cc.bridge.enterprise_value is None else math.isclose(
            ev, cc.bridge.enterprise_value / 1e6, rel_tol=1e-9)
        for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
            m, got = cc.multiples[spec.key], book.value("Comps", f"{col}{r}")
            assert got == "NM" if m.value is None else math.isclose(got, m.value, rel_tol=1e-9)
