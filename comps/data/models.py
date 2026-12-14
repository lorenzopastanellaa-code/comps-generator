"""Provider-independent data model.

Every data provider (yfinance today, a paid provider later) must return a ``CompanyData``.
Everything downstream (FX, multiples, Excel) only depends on this class, which is what makes
the data layer swappable.

Units: all monetary amounts are in FULL units (not millions) of the currency named in the
matching ``*_currency`` field. Conversion to millions happens only for display / Excel.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

# Fields grouped by which currency they are expressed in (used by fx.convert_company).
PRICE_FIELDS = ("price", "market_cap", "provider_market_cap")
FINANCIAL_FIELDS = (
    "total_debt",
    "lease_liabilities",
    "cash_and_equivalents",
    "short_term_investments",
    "cash",
    "minority_interest",
    "preferred_equity",
    "revenue_ltm",
    "ebitda_ltm",
    "ebit_ltm",
    "d_and_a_ltm",
    "net_income_ltm",
)
ESTIMATE_FIELDS = ("revenue_ntm", "ebitda_ntm", "ebit_ntm", "net_income_ntm", "eps_ntm")


@dataclass(frozen=True)
class FxInfo:
    """Records how a CompanyData was converted to the reporting currency."""

    reporting_currency: str
    fx_date: date                       # valuation date requested for ALL rates
    original_price_currency: str
    original_financial_currency: str
    original_estimates_currency: str | None
    rate_price: float                   # reporting-ccy units per 1 unit of original price ccy
    rate_financials: float
    rate_estimates: float | None
    rate_dates: tuple[date, ...]        # actual market dates of the rates (may be < fx_date on holidays)
    source: str


@dataclass(frozen=True)
class CompanyData:
    # --- Identity ---------------------------------------------------------------------------
    ticker: str
    name: str
    country: str | None
    exchange: str | None
    sector: str | None
    industry: str | None

    # --- Currencies: the unit of the numbers below ------------------------------------------
    price_currency: str                 # price & market cap (e.g. GBP for an LSE listing)
    financial_currency: str             # balance sheet & LTM P&L (e.g. USD for HSBC)
    estimates_currency: str | None      # NTM consensus estimates

    # --- Market data ------------------------------------------------------------------------
    price: float
    shares_outstanding: float           # basic shares, full count
    market_cap: float                   # = price x shares (computed by us)
    provider_market_cap: float | None   # provider's figure, kept ONLY as a sanity check

    # --- Balance sheet (EV bridge components) -----------------------------------------------
    balance_sheet_date: date | None
    total_debt: float | None            # as reported by provider; may include lease liabilities
    lease_liabilities: float | None     # lease part of total_debt, if separately reported
    cash_and_equivalents: float | None
    short_term_investments: float | None
    cash: float | None                  # cash & equivalents + short-term investments
    minority_interest: float | None
    preferred_equity: float | None

    # --- LTM (last twelve months) -----------------------------------------------------------
    ltm_period_end: date | None
    ltm_basis: str                      # how LTM was built, e.g. "Sum of 4 quarters"
    revenue_ltm: float | None
    ebitda_ltm: float | None            # = EBIT + D&A
    ebit_ltm: float | None              # = reported operating income
    d_and_a_ltm: float | None
    net_income_ltm: float | None        # attributable to common shareholders

    # --- NTM (next twelve months, consensus) -----------------------------------------------
    ntm_basis: str
    revenue_ntm: float | None
    ebitda_ntm: float | None
    ebit_ntm: float | None
    net_income_ntm: float | None        # = NTM EPS x current shares (approximation)
    eps_ntm: float | None

    # --- Dates & provenance -----------------------------------------------------------------
    fiscal_year_end: str | None         # month name, e.g. "September"
    last_fiscal_year_end: date | None
    data_date: date                     # date of the share price
    fetched_at: datetime
    source: str
    warnings: tuple[str, ...] = field(default_factory=tuple)
    fx: FxInfo | None = None            # set once converted to a reporting currency

    # --- Context used only by the consistency and ownership checks (never in a multiple) ------
    revenue_growth: float | None = None   # latest reported quarter, year-on-year (0.10 = 10%)
    insiders_held: float | None = None    # share of the company held by insiders and strategic holders
    parent_name: str | None = None        # parent company named in the provider's business description
    minority_income_share: float | None = None   # share of the latest year's consolidated net income that
                                          # belongs to minority shareholders (0.59 = 59%)


@dataclass(frozen=True)
class ScreeningData:
    """Light-weight data used only to screen and rank peer candidates (one provider call).

    The final comps use the full CompanyData build-up; screening ratios come from the provider's
    summary fields so that thousands of candidates can be checked cheaply.
    """

    ticker: str
    name: str | None
    currency: str | None                # currency of market_cap (ISO major unit)
    market_cap: float | None            # full units, native currency
    revenue_growth: float | None        # most recent quarter, year-on-year (0.10 = 10%)
    ebitda_margin: float | None         # LTM EBITDA / LTM revenue
    source: str
    flags: tuple[str, ...] = ()         # data-quality notes shown next to the candidate
    size_unreliable: bool = False       # market cap could not be reconciled with price x shares:
                                        # the company is listed but left out of the scoring (D-054)
    # Ownership and holding-company checks (D-065). All optional: a missing value never drops a peer.
    insiders_held: float | None = None  # share of the company held by insiders and strategic holders
    parent_name: str | None = None      # parent company named in the provider's business description
    revenue: float | None = None        # LTM revenue as the provider's summary reports it (full units)
    ebitda: float | None = None         # LTM EBITDA, same source
    financial_currency: str | None = None   # currency of revenue and EBITDA
