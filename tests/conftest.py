"""Shared test helpers: synthetic yfinance-shaped data (no network needed)."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from comps.data.cache import Cache
from comps.data.fetch import RawCompanyData

QUARTERS = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
YEARS = pd.to_datetime(["2025-12-31", "2024-12-31"])


def frame(rows: dict[str, list], cols) -> pd.DataFrame:
    return pd.DataFrame({c: [rows[r][i] for r in rows] for i, c in enumerate(cols)}, index=list(rows))


def estimates(avg0, avg1, ccy="EUR", n=10) -> pd.DataFrame:
    return pd.DataFrame(
        {"avg": [np.int64(avg0) if isinstance(avg0, int) else avg0, np.int64(avg1) if isinstance(avg1, int) else avg1],
         "numberOfAnalysts": [n, n], "currency": [ccy, ccy]},
        index=["0y", "+1y"],
    )


def make_raw(**overrides) -> RawCompanyData:
    """A clean, fully populated company. Quarterly revenue 100/110/120/130, etc."""
    q_income = frame(
        {
            "Gross Profit": [60, 55, 50, 45, 40],
            "Cost Of Revenue": [70, 65, 60, 55, 50],         # -> revenue 130/120/110/100/90
            "Operating Revenue": [125, 115, 105, 95, 85],    # deliberately lower than GP + COGS
            "Operating Income": [30, 25, 20, 15, 10],
            "EBIT": [99, 99, 99, 99, 99],                     # must NOT be used
            "Reconciled Depreciation": [5, 5, 5, 5, 5],
            "Net Income Common Stockholders": [20, 18, 16, 14, 12],
        },
        QUARTERS,
    )
    q_cashflow = frame({"Depreciation And Amortization": [6, 6, 6, 6, 6]}, QUARTERS)
    a_income = frame(
        {
            "Gross Profit": [180, 160],
            "Cost Of Revenue": [220, 200],                    # -> revenue 400 / 360
            "Operating Income": [60, 50],
            "Net Income Common Stockholders": [50, 40],
        },
        YEARS,
    )
    a_cashflow = frame({"Depreciation And Amortization": [20, 18]}, YEARS)
    q_balance = frame(
        {
            "Total Debt": [500, 510, 520, 530, 540],
            "Capital Lease Obligations": [50, 50, 50, 50, 50],
            "Cash And Cash Equivalents": [200, 190, 180, 170, 160],
            "Other Short Term Investments": [30, 30, 30, 30, 30],
            "Cash Cash Equivalents And Short Term Investments": [230, 220, 210, 200, 190],
            "Minority Interest": [15, 15, 15, 15, 15],
            "Ordinary Shares Number": [100, 100, 100, 100, 100],
        },
        QUARTERS,
    )
    info = {
        "longName": "Test Co S.p.A.",
        "country": "Italy",
        "exchange": "MIL",
        "currency": "EUR",
        "financialCurrency": "EUR",
        "sector": "Consumer Cyclical",
        "industry": "Auto Manufacturers",
        "currentPrice": 20.0,
        "sharesOutstanding": 100.0,
        "marketCap": 2000.0,
        # 2026-12-11 15:00 UTC
        "regularMarketTime": int(datetime(2026, 12, 11, 15, tzinfo=timezone.utc).timestamp()),
        "exchangeTimezoneName": "Europe/Rome",
        "lastFiscalYearEnd": int(datetime(2025, 12, 31, tzinfo=timezone.utc).timestamp()),
        "nextFiscalYearEnd": int(datetime(2026, 12, 31, tzinfo=timezone.utc).timestamp()),
    }
    frames = {
        "q_income": q_income,
        "a_income": a_income,
        "q_cashflow": q_cashflow,
        "a_cashflow": a_cashflow,
        "q_balance": q_balance,
        "a_balance": None,
        "revenue_estimate": estimates(500, 600),
        "earnings_estimate": estimates(2.0, 3.0),
    }
    info.update(overrides.pop("info", {}))
    frames.update(overrides.pop("frames", {}))
    assert not overrides, f"unknown overrides {overrides}"
    return RawCompanyData("TEST.MI", info, frames, datetime(2026, 12, 12, tzinfo=timezone.utc))


@pytest.fixture
def raw():
    return make_raw()


@pytest.fixture
def cache(tmp_path):
    return Cache(tmp_path / "test_cache.sqlite")


# --------------------------------------------------------------------------------------------
# Clean CompanyData factory for calc tests (round numbers, full units)
# --------------------------------------------------------------------------------------------

def make_company(ticker="PEER", **overrides):
    from datetime import date, datetime, timezone

    from comps.data.models import CompanyData

    base = dict(
        ticker=ticker, name=f"{ticker} Corp", country="United States", exchange="NYQ",
        sector="Industrials", industry="Machinery",
        price_currency="USD", financial_currency="USD", estimates_currency="USD",
        price=10.0, shares_outstanding=100.0, market_cap=1000.0, provider_market_cap=1000.0,
        balance_sheet_date=date(2026, 9, 30),
        total_debt=300.0, lease_liabilities=50.0, cash_and_equivalents=80.0,
        short_term_investments=20.0, cash=100.0, minority_interest=40.0, preferred_equity=10.0,
        ltm_period_end=date(2026, 9, 30), ltm_basis="Sum of last 4 quarters",
        revenue_ltm=1250.0, ebitda_ltm=250.0, ebit_ltm=125.0, d_and_a_ltm=125.0, net_income_ltm=80.0,
        ntm_basis="test", revenue_ntm=1250.0 * 1.1, ebitda_ntm=None, ebit_ntm=None,
        net_income_ntm=100.0, eps_ntm=1.0,
        fiscal_year_end="December", last_fiscal_year_end=date(2025, 12, 31),
        data_date=date(2026, 12, 11), fetched_at=datetime(2026, 12, 12, tzinfo=timezone.utc),
        source="test", warnings=(),
    )
    base.update(overrides)
    return CompanyData(**base)
