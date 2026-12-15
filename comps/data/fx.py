"""FX conversion to a single reporting currency (default USD).

Rules (see DECISIONS.md):
- Every figure of every company is converted at the spot rate of ONE valuation date (``as_of``),
  so the whole comps table is on the same FX basis.
- A rate is quoted as "reporting-currency units per 1 unit of original currency":
  value_in_reporting = value_in_original x rate.
- Minor currency units (GBp pence, ZAc cents, ILA agorot) are converted to the major unit
  BEFORE any FX conversion. A London price of 1,250 GBp is GBP 12.50.
- If the requested date is a weekend/holiday, the latest close on or before it is used, and the
  actual rate date is recorded.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Callable, Protocol

import pandas as pd

from comps.data.cache import Cache
from comps.data.models import ESTIMATE_FIELDS, FINANCIAL_FIELDS, PRICE_FIELDS, CompanyData, FxInfo

DEFAULT_REPORTING_CURRENCY = "USD"

# Exchange quote units that are 1/100 of an ISO currency. Case matters: "GBp" is pence, "GBP" pounds.
MINOR_UNITS: dict[str, tuple[str, float]] = {
    "GBp": ("GBP", 0.01),
    "GBX": ("GBP", 0.01),
    "ZAc": ("ZAR", 0.01),
    "ZAC": ("ZAR", 0.01),
    "ILA": ("ILS", 0.01),
}


class FxError(Exception):
    """Raised when no FX rate can be found."""


class FxProviderError(FxError):
    """The provider is unavailable, including for other pairs."""


def normalize_currency(code: str) -> tuple[str, float]:
    """Return (ISO major currency, factor to multiply values by). E.g. "GBp" -> ("GBP", 0.01)."""
    if code is None:
        raise ValueError("currency code is None")
    code = code.strip()
    if code in MINOR_UNITS:
        return MINOR_UNITS[code]
    return code.upper(), 1.0


@dataclass(frozen=True)
class FxQuote:
    base: str            # original currency
    quote: str           # reporting currency
    rate: float          # quote units per 1 base unit
    rate_date: date      # market date the rate comes from
    source: str


class FxProvider(Protocol):
    name: str

    def rate(self, base: str, quote: str, as_of: date) -> FxQuote: ...


# A history function returns a Series of daily closes indexed by date for a provider symbol.
HistoryFn = Callable[[str, date, date], "pd.Series | None"]


def _yf_history(symbol: str, start: date, end: date) -> pd.Series | None:
    import yfinance as yf

    try:
        hist = yf.Ticker(symbol).history(start=start, end=end, auto_adjust=False)
    except Exception as exc:
        # Missing pairs allow inversion. A provider refusal must stop the lookup.
        from comps.data.fetch import describe_refusal
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403, 429, 502, 503, 504) or isinstance(exc, TimeoutError) or any(
                word in type(exc).__name__.lower() for word in ("timeout", "ratelimit")):
            raise FxProviderError(f"Yahoo Finance FX unavailable ({describe_refusal(exc)})") from exc
        return None
    if hist is None or hist.empty or "Close" not in hist:
        return None
    closes = hist["Close"].dropna()
    closes.index = [ts.date() for ts in closes.index]
    return closes


class YFinanceFxProvider:
    """FX rates from Yahoo Finance currency pairs (e.g. EURUSD=X), cached locally.

    Lookup order: direct pair (EURUSD=X) -> inverse pair (USDEUR=X) -> cross via USD.
    """

    name = "yfinance"
    LOOKBACK_DAYS = 10

    def __init__(self, cache: Cache | None = None, history_fn: HistoryFn | None = None):
        self.cache = cache if cache is not None else Cache()
        self.history_fn = history_fn or _yf_history

    # --- single Yahoo symbol, last close on or before as_of ----------------------------------
    def _close(self, symbol: str, as_of: date) -> tuple[float, date] | None:
        key = f"fx:{symbol}:{as_of.isoformat()}"
        # Past dates can never change -> cache forever. Today's rate may still move -> 24h TTL.
        ttl = None if as_of < date.today() else self.cache.ttl
        hit = self.cache.get(key, ttl=ttl)
        if hit is not None:
            return hit["rate"], date.fromisoformat(hit["date"])

        start = as_of - timedelta(days=self.LOOKBACK_DAYS)
        try:
            closes = self.history_fn(symbol, start, as_of + timedelta(days=1))
        except FxError:
            raise
        except Exception:
            closes = None
        if closes is None or len(closes) == 0:
            return None
        closes = closes[[d <= as_of for d in closes.index]]
        closes = closes[[v is not None and not math.isnan(v) and v > 0 for v in closes.values]]
        if len(closes) == 0:
            return None
        rate_date = max(closes.index)
        rate = float(closes[rate_date])
        self.cache.set(key, {"rate": rate, "date": rate_date.isoformat()})
        return rate, rate_date

    def _pair(self, base: str, quote: str, as_of: date) -> tuple[float, date] | None:
        direct = self._close(f"{base}{quote}=X", as_of)
        if direct:
            return direct
        inverse = self._close(f"{quote}{base}=X", as_of)
        if inverse:
            return 1.0 / inverse[0], inverse[1]
        return None

    def rate(self, base: str, quote: str, as_of: date) -> FxQuote:
        if base == quote:
            return FxQuote(base, quote, 1.0, as_of, "identity")
        pair = self._pair(base, quote, as_of)
        if pair is None and "USD" not in (base, quote):
            leg1 = self._pair(base, "USD", as_of)
            leg2 = self._pair("USD", quote, as_of)
            if leg1 and leg2:
                pair = (leg1[0] * leg2[0], min(leg1[1], leg2[1]))
        if pair is None:
            raise FxError(f"No FX rate found for {base}->{quote} on or before {as_of}")
        return FxQuote(base, quote, pair[0], pair[1], self.name)


def get_fx_rate(base: str, quote: str, as_of: date, provider: FxProvider | None = None) -> FxQuote:
    """Rate to convert 1 unit of ``base`` into ``quote`` as of ``as_of`` (minor units handled)."""
    base_iso, base_factor = normalize_currency(base)
    quote_iso, quote_factor = normalize_currency(quote)
    if base_iso == quote_iso:
        fx = FxQuote(base_iso, quote_iso, 1.0, as_of, "identity")
    else:
        fx = (provider or YFinanceFxProvider()).rate(base_iso, quote_iso, as_of)
    rate = fx.rate * base_factor / quote_factor
    return FxQuote(base, quote, rate, fx.rate_date, fx.source)


def _scale(company: CompanyData, fields: tuple[str, ...], rate: float) -> dict:
    out = {}
    for f in fields:
        v = getattr(company, f)
        out[f] = None if v is None else v * rate
    return out


def convert_company(
    company: CompanyData,
    reporting_currency: str = DEFAULT_REPORTING_CURRENCY,
    as_of: date | None = None,
    provider: FxProvider | None = None,
) -> CompanyData:
    """Return a copy of ``company`` with every monetary field in ``reporting_currency``.

    Price/market cap, financial statements and estimates may each be in a different currency
    (e.g. HSBC: price in GBp, financials in USD), so each group gets its own rate - all taken
    on the same ``as_of`` date. Shares are not monetary and are left unchanged.
    """
    if company.fx is not None:
        raise ValueError(f"{company.ticker} is already converted to {company.fx.reporting_currency}")
    as_of = as_of or company.data_date
    provider = provider or YFinanceFxProvider()
    rc, _ = normalize_currency(reporting_currency)

    fx_price = get_fx_rate(company.price_currency, rc, as_of, provider)
    fx_fin = get_fx_rate(company.financial_currency, rc, as_of, provider)
    fx_est = (
        get_fx_rate(company.estimates_currency, rc, as_of, provider)
        if company.estimates_currency
        else None
    )

    changes = {}
    changes.update(_scale(company, PRICE_FIELDS, fx_price.rate))
    changes.update(_scale(company, FINANCIAL_FIELDS, fx_fin.rate))
    if fx_est is not None:
        changes.update(_scale(company, ESTIMATE_FIELDS, fx_est.rate))

    rate_dates = tuple(sorted({q.rate_date for q in (fx_price, fx_fin, fx_est) if q is not None}))
    info = FxInfo(
        reporting_currency=rc,
        fx_date=as_of,
        original_price_currency=company.price_currency,
        original_financial_currency=company.financial_currency,
        original_estimates_currency=company.estimates_currency,
        rate_price=fx_price.rate,
        rate_financials=fx_fin.rate,
        rate_estimates=fx_est.rate if fx_est else None,
        rate_dates=rate_dates,
        source=provider.name,
    )
    return replace(
        company,
        **changes,
        price_currency=rc,
        financial_currency=rc,
        estimates_currency=rc if company.estimates_currency else None,
        fx=info,
    )
