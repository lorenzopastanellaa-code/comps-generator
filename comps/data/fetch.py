"""Fetch and normalize company data for one ticker.

Design (so the data source can be swapped for a paid provider later):

    DataProvider.fetch(ticker) -> CompanyData        <- the only thing the rest of the app uses
        YFinanceProvider: get_raw() (cached)  ->  normalize_yfinance()  ->  CompanyData

``normalize_yfinance`` is a pure function (no network), so all finance logic is unit-tested
offline with synthetic data.

Run ``python -m comps.data.fetch AAPL RACE.MI 7203.T`` to print a readable summary.
"""

from __future__ import annotations

import argparse
import logging
import math
import numbers
import re
import statistics
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import pandas as pd

from comps.data.cache import Cache, df_from_json, df_to_json
from comps.data.fx import normalize_currency
from comps.data.models import CompanyData, ScreeningData


# Cache key for "the provider says this symbol does not exist" (see YFinanceProvider.get_info).
UNKNOWN_KEY = "yf:404:"


class DataFetchError(Exception):
    """Raised when a ticker cannot be fetched or has no usable data."""


class DataProvider(Protocol):
    name: str

    def fetch(self, ticker: str, refresh: bool = False) -> CompanyData: ...

    def screen(self, ticker: str, refresh: bool = False) -> ScreeningData | None: ...


# ============================================================================================
# Raw provider payload (what we cache)
# ============================================================================================

STATEMENT_KEYS = ("q_income", "a_income", "q_cashflow", "a_cashflow", "q_balance", "a_balance")
ESTIMATE_KEYS = ("revenue_estimate", "earnings_estimate")


@dataclass
class RawCompanyData:
    ticker: str
    info: dict[str, Any]
    frames: dict[str, pd.DataFrame | None]
    fetched_at: datetime

    def to_json(self) -> dict:
        return {
            "ticker": self.ticker,
            "info": self.info,
            "frames": {k: df_to_json(v) for k, v in self.frames.items()},
            "fetched_at": self.fetched_at.isoformat(),
        }

    @classmethod
    def from_json(cls, obj: dict) -> "RawCompanyData":
        frames = {
            k: df_from_json(v, date_columns=k in STATEMENT_KEYS) for k, v in obj["frames"].items()
        }
        return cls(obj["ticker"], obj["info"], frames, datetime.fromisoformat(obj["fetched_at"]))


# ============================================================================================
# yfinance provider
# ============================================================================================

log = logging.getLogger(__name__)

# How often the same kind of refusal is written to the server log (seconds). A peer screen asks for
# hundreds of companies; one line a minute says what is happening without flooding the log.
REFUSAL_LOG_EVERY = 60.0


def _show_provider_errors() -> bool:
    """Make yfinance raise HTTP errors instead of hiding them; False if this version cannot.

    By default the library swallows a failed request and returns an (almost) empty answer. A refusal
    (rate limit, blocked address, expired session) then looks exactly like "this ticker does not
    exist", and the app used to remember that for a day. With errors visible the two cases can be
    told apart by the HTTP status (D-071). The switch is process-wide, so every other call to the
    library in this project is wrapped in its own try/except.
    """
    try:
        from yfinance.config import YfConfig

        YfConfig.debug.hide_exceptions = False
        return True
    except Exception:           # an older yfinance without this switch: behaviour is as before D-071
        return False


def _unknown_symbol(exc: BaseException) -> bool:
    """True when the provider itself answered "no such symbol" (HTTP 404)."""
    return getattr(getattr(exc, "response", None), "status_code", None) == 404


def describe_refusal(exc: BaseException) -> str:
    """One short line for the log and the error message: 'HTTP 429 Too Many Requests', 'YFRateLimitError: ...'."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status:
        body = " ".join(str(getattr(response, "text", "") or "").split())
        # Yahoo wraps its reason in JSON ({"finance": {"error": {"description": "Invalid Crumb"}}});
        # the description alone is what a reader needs.
        found = re.search(r'"description"\s*:\s*"([^"]+)"', body)
        body = (found.group(1) if found else body)[:120]
        return f"HTTP {status}" + (f" {body}" if body else "")
    text = " ".join(str(exc).split())[:160]
    return type(exc).__name__ + (f": {text}" if text else "")


# How often the session check below may run (seconds): two extra requests, only after a refusal.
SESSION_CHECK_EVERY = 600.0
_YAHOO_COOKIE_URL = "https://fc.yahoo.com"
_YAHOO_TOKEN_URL = "https://query1.finance.yahoo.com/v1/test/getcrumb"


def session_check(session: Any = None) -> str:
    """Ask Yahoo for a session the way the data library does; one line on what came back.

    Yahoo's company-summary requests need a cookie and a session token. When the summary is refused
    with "Invalid Crumb", the cause is one step earlier: this server could not get a cookie, or was
    refused a token (typically HTTP 429 for a shared address). The line goes to the server log so
    the cause can be read there. Only status codes, cookie NAMES and the host that answered are
    reported; the token itself is never written anywhere.
    """
    try:
        if session is None:
            from curl_cffi import requests as curl

            session = curl.Session(impersonate="chrome")
        cookie = session.get(_YAHOO_COOKIE_URL, timeout=15, allow_redirects=True)
        names = sorted({c.name for c in session.cookies.jar})
        host = str(getattr(cookie, "url", "")).split("/")[2:3]
        token = session.get(_YAHOO_TOKEN_URL, timeout=15, allow_redirects=True)
        body = " ".join(str(token.text or "").split())
        # A token is a short opaque string; anything else (JSON error, HTML page, empty) is not one.
        received = token.status_code == 200 and 0 < len(body) < 40 and not any(ch in body for ch in "<{ ")
        said = "token received" if received else f"no token: {body[:100]!r}"
        return (f"cookie request HTTP {cookie.status_code} from {host[0] if host else '?'} "
                f"(cookies: {', '.join(names) or 'none'}); token request HTTP {token.status_code}, {said}")
    except Exception as exc:
        return f"could not be completed ({describe_refusal(exc)})"


def _summary(ticker):
    """Retry a timeout or temporary server error once, using a fresh Ticker object."""
    import yfinance as yf

    for attempt in range(2):
        try:
            tk = yf.Ticker(ticker)
            return tk, tk.info or {}
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            timeout = isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower()
            if attempt or not (status in (502, 503, 504) or (not status and timeout)):
                raise
            time.sleep(0.35)


def _require_financials(raw: RawCompanyData) -> RawCompanyData:
    if not any(raw.frames.get(k) is not None and not raw.frames[k].empty for k in ("q_income", "a_income")):
        raise DataFetchError(f"{raw.ticker}: incomplete financials, no income statement available")
    return raw


class YFinanceProvider:
    """Yahoo Finance via the unofficial ``yfinance`` package. Raw responses cached for 24h."""

    name = "yfinance"

    def __init__(self, cache: Cache | None = None):
        self.cache = cache if cache is not None else Cache()
        # yfinance logs raw HTTP 404s for stale tickers; we handle those ourselves (cached as "not found").
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
        _show_provider_errors()
        # ticker -> why the provider did not answer on the last attempt (cleared by a good answer).
        self.failures: dict[str, str] = {}
        self._refusal_logged: dict[str, float] = {}
        self._session_checked = -SESSION_CHECK_EVERY

    def failure_reason(self, ticker: str) -> str | None:
        """Why the last request for this ticker got no answer, or None if it was answered."""
        return self.failures.get(ticker.strip().upper())

    def _refused(self, ticker: str, exc: BaseException) -> None:
        """Remember and log a refusal. Nothing is cached, so the next run asks again."""
        reason = describe_refusal(exc)
        if any(self.cache.get(f"yf:{kind}:{ticker}", ttl=None) is not None
               and self.cache.get(f"yf:{kind}:{ticker}") is None for kind in ("info", "raw")):
            reason += " (stale cache ignored)"
        self.failures[ticker] = reason
        kind = reason.split(":")[0][:40]
        now = time.monotonic()
        if now - self._refusal_logged.get(kind, -REFUSAL_LOG_EVERY) >= REFUSAL_LOG_EVERY:
            self._refusal_logged[kind] = now
            log.warning("Yahoo Finance did not answer for %s (%s); not cached, will be asked again", ticker, reason)
        if now - self._session_checked >= SESSION_CHECK_EVERY:
            self._session_checked = now
            log.warning("Yahoo Finance session check: %s", self.session_check())

    # A seam for tests: the real check makes two requests.
    session_check = staticmethod(session_check)

    def get_raw(self, ticker: str, refresh: bool = False) -> RawCompanyData:
        ticker = ticker.strip().upper()
        key = f"yf:raw:{ticker}"
        if not refresh:
            hit = self.cache.get(key)
            if hit is not None:
                return _require_financials(RawCompanyData.from_json(hit))
        raw = _require_financials(self._download(ticker))
        normalize_yfinance(raw)  # Do not replace good cached data with an unusable response.
        self.cache.set(key, raw.to_json())
        return raw

    def _download(self, ticker: str) -> RawCompanyData:
        try:
            tk, info = _summary(ticker)
        except Exception as exc:
            if _unknown_symbol(exc):        # the provider answered: no such symbol
                raise DataFetchError(f"{ticker}: ticker not found on Yahoo Finance (HTTP 404)") from exc
            self._refused(ticker, exc)      # rate limit, blocked address, network
            raise DataFetchError(
                f"{ticker}: could not download data from Yahoo Finance ({self.failure_reason(ticker)})") from exc
        if not info or _first(info, "currentPrice", "regularMarketPrice", "previousClose") is None:
            raise DataFetchError(f"{ticker}: incomplete Yahoo Finance response, price unavailable")
        self.failures.pop(ticker, None)

        def safe(attr: str) -> pd.DataFrame | None:
            try:
                df = getattr(tk, attr)
                return df if isinstance(df, pd.DataFrame) and not df.empty else None
            except Exception as exc:
                if _unknown_symbol(exc) or isinstance(exc, AttributeError):
                    return None
                self._refused(ticker, exc)
                raise DataFetchError(f"{ticker}: {attr} unavailable ({self.failure_reason(ticker)})") from exc

        frames = {
            "q_income": safe("quarterly_income_stmt"),
            "a_income": safe("income_stmt"),
            "q_cashflow": safe("quarterly_cashflow"),
            "a_cashflow": safe("cashflow"),
            "q_balance": safe("quarterly_balance_sheet"),
            "a_balance": safe("balance_sheet"),
            "revenue_estimate": safe("revenue_estimate"),
            "earnings_estimate": safe("earnings_estimate"),
        }
        return RawCompanyData(ticker, info, frames, datetime.now(timezone.utc))

    def fetch(self, ticker: str, refresh: bool = False) -> CompanyData:
        return normalize_yfinance(self.get_raw(ticker, refresh=refresh), source=self.name)

    def get_info(self, ticker: str, refresh: bool = False) -> dict[str, Any] | None:
        """Only the summary 'info' dict (1 HTTP call). Reuses a cached full download if present.

        Three outcomes, kept apart on purpose (D-071):
          * an answer with a price: cached and returned;
          * the provider says the symbol does not exist (HTTP 404):
            remembered as unknown for the cache's lifetime, so a screen does not ask again;
          * the provider does not answer (rate limit, blocked address, network): nothing is cached,
            the reason is kept for the error message, and the next run asks again.
        """
        ticker = ticker.strip().upper()
        if not refresh:
            full = self.cache.get(f"yf:raw:{ticker}")
            if full is not None:
                return full["info"]
            hit = self.cache.get(f"yf:info:{ticker}")
            if hit:
                return hit
            # An EMPTY entry under this key is from before D-071, when a refusal was stored the same
            # way as an unknown ticker. It cannot be trusted, so it is ignored and asked again.
            if self.cache.get(f"{UNKNOWN_KEY}{ticker}") is not None:
                return None
        try:
            _, info = _summary(ticker)
        except Exception as exc:
            if not _unknown_symbol(exc):
                self._refused(ticker, exc)
                return None
            self.failures.pop(ticker, None)
            self.cache.set(f"{UNKNOWN_KEY}{ticker}", {"unknown": True})
            return None
        self.failures.pop(ticker, None)
        if _first(info, "currentPrice", "regularMarketPrice", "previousClose") is None:
            self.failures[ticker] = "incomplete Yahoo Finance response, price unavailable"
            return None
        self.cache.delete(f"{UNKNOWN_KEY}{ticker}")
        self.cache.set(f"yf:info:{ticker}", info)
        return info

    def unknown(self, ticker: str) -> bool:
        return self.cache.get(f"{UNKNOWN_KEY}{ticker}") is not None

    def screen(self, ticker: str, refresh: bool = False) -> ScreeningData | None:
        info = self.get_info(ticker, refresh=refresh)
        return screening_from_info(ticker, info, source=self.name) if info else None


def fetch_company(ticker: str, provider: DataProvider | None = None, refresh: bool = False) -> CompanyData:
    """Public entry point: clean CompanyData for one ticker (native currencies)."""
    return (provider or YFinanceProvider()).fetch(ticker, refresh=refresh)


# ============================================================================================
# Normalization (pure functions, unit-tested)
# ============================================================================================

# Row-name candidates in order of preference (Yahoo labels vary across versions / companies).
REVENUE_ROWS = ("Total Revenue", "Operating Revenue", "Revenue")
GROSS_PROFIT_ROWS = ("Gross Profit",)
COST_OF_REVENUE_ROWS = ("Cost Of Revenue", "Reconciled Cost Of Revenue")
OPERATING_INCOME_ROWS = ("Operating Income", "Total Operating Income As Reported")
DA_CASHFLOW_ROWS = ("Depreciation And Amortization", "Depreciation Amortization Depletion")
DA_INCOME_ROWS = ("Reconciled Depreciation",)
NET_INCOME_ROWS = ("Net Income Common Stockholders", "Net Income")

# Quarter ends are 3 months apart; allow for 52/53-week calendars and Yahoo's date rounding.
QUARTER_GAP_DAYS = (80, 100)
ONE_OFF_MIN_EXCESS = 0.02  # operating income above gross profit by this share of revenue = one-off flag
EBITDA_MARGIN_GAP = 0.15 # flag when our LTM EBITDA margin is this far (as a fraction) from the provider's
STALE_LTM_DAYS = 270 # warn if the latest financials are more than ~9 months old
MULTI_CLASS_TOLERANCE = 0.05


def _is_num(v: Any) -> bool:
    """True for real numbers incl. numpy scalars; False for None, NaN, bools and strings."""
    return isinstance(v, numbers.Real) and not isinstance(v, bool) and not math.isnan(float(v))


def _first(d: dict, *keys: str) -> Any:
    for k in keys:
        v = d.get(k)
        if v is not None and not (isinstance(v, float) and math.isnan(v)):
            return v
    return None


def _row(df: pd.DataFrame | None, candidates: tuple[str, ...]) -> pd.Series | None:
    """First candidate row that exists and has at least one value."""
    if df is None:
        return None
    for name in candidates:
        if name in df.index:
            s = pd.to_numeric(df.loc[name], errors="coerce")
            if isinstance(s, pd.DataFrame):  # duplicated row label
                s = s.iloc[0]
            if s.notna().any():
                return s
    return None


def _value(series: pd.Series | None, col) -> float | None:
    if series is None or col not in series.index:
        return None
    v = series[col]
    return float(v) if _is_num(v) else None


def _sorted_cols(df: pd.DataFrame | None) -> list[pd.Timestamp]:
    return [] if df is None else sorted(df.columns, reverse=True)


def _ts_to_date(ts: Any, tz: str | None = None) -> date | None:
    if not _is_num(ts):
        return None
    zone = timezone.utc
    if tz:
        try:
            zone = ZoneInfo(tz)
        except Exception:
            pass
    return datetime.fromtimestamp(ts, zone).date()


@dataclass
class _Flows:
    revenue: float | None = None
    ebit: float | None = None
    d_and_a: float | None = None
    net_income: float | None = None
    period_end: date | None = None
    basis: str = "n/a"
    warnings: list[str] = field(default_factory=list)

    @property
    def ebitda(self) -> float | None:
        return self.ebit + self.d_and_a if _is_num(self.ebit) and _is_num(self.d_and_a) else None


def revenue_row(df: pd.DataFrame | None) -> pd.Series | None:
    """Total revenue per period.

    Preference: 'Total Revenue' -> Gross Profit + Cost of Revenue -> 'Operating Revenue'.
    Yahoo's 'Operating Revenue' can exclude revenue lines (Ferrari FY2025: 6,825m vs reported
    net revenues of 7,146m = GP + COGS), so GP + COGS is preferred when both exist.
    """
    if df is None:
        return None
    if "Total Revenue" in df.index:
        total = _row(df, ("Total Revenue",))
        if total is not None:
            return total
    gp, cogs = _row(df, GROSS_PROFIT_ROWS), _row(df, COST_OF_REVENUE_ROWS)
    if gp is not None and cogs is not None:
        rebuilt = gp + cogs
        if rebuilt.notna().any():
            return rebuilt
    return _row(df, REVENUE_ROWS)


YEAR_LENGTH_DAYS = (350, 380)    # a normal fiscal year (52/53-week years included)
YTD_OUT_OF_LINE = 1.5            # a year-to-date column must be this many times a single quarter


def _cumulative_quarters(q_income: pd.DataFrame | None, a_income: pd.DataFrame | None,
                         cols: list[pd.Timestamp] | None = None) -> set[int]:
    """Months-before-fiscal-year-end of the quarterly columns that hold year-to-date figures.

    Some Japanese (and a few other) filers report Q3 as the nine months to date and Q2 as the six
    months to date; Yahoo then shows those year-to-date figures in the quarterly columns. Summing
    them as if they were single quarters double-counts revenue AND profit (Konami: LTM revenue
    +39% vs the provider's). The giveaway is arithmetic, with the annual statement as anchor: a
    true Q3 plus the standalone Q4 cannot add up to the whole fiscal year (Q1 and Q2 are missing),
    so "Q3 + Q4 = full year" means the Q3 column is nine-month YTD; "Q2 + Q3 + Q4 = full year"
    means Q2 is six-month YTD; "Q4 = full year" means Q4 is twelve-month YTD.

    The identity alone also holds for honest companies, so it must pass four tests:
      1. Out of line: the suspect column must be more than 1.5x the other quarters in the identity
         (a nine-month column is about 3x a quarter). A start-up whose first half is tiny has Q3
         and Q4 of similar size, so Q3 + Q4 = year there without any cumulation.
      2. Normal year: the fiscal year must be about twelve months (year-end dates 350-380 days
         apart). After a fiscal-year change the stub "year" is nine months, and three real
         quarters add up to it.
      3. Right year: the evidence comes from the latest fiscal year with quarterly data, and only
         if that year still covers the quarters that go into the LTM sum (`cols`). An old year
         that is no longer in the sum cannot switch the quarterly LTM off.
      4. Tolerance: the identity holds within 2% of the annual figure.
    Returns the offsets (0 = Q4, 3 = Q3, 6 = Q2) found cumulative; the same column in the current
    year is caught even when that year's annual statement is not out yet.
    """
    q_rev, a_rev = revenue_row(q_income), revenue_row(a_income)
    if q_rev is None or a_rev is None:
        return set()

    def near(x: float, y: float) -> bool:
        return abs(x - y) <= 0.02 * abs(y)

    def quarter_before(fye: pd.Timestamp, months: int) -> pd.Timestamp | None:
        target = fye - pd.DateOffset(months=months)
        for c in q_rev.index:
            if _is_num(q_rev.get(c)) and abs((c - target).days) <= 12:
                return c
        return None

    def out_of_line(suspect: float, others: list[float]) -> bool:
        others = [o for o in others if o > 0]
        return bool(others) and suspect > YTD_OUT_OF_LINE * statistics.median(others)

    a_cols = _sorted_cols(a_income)  # newest first: only the latest year with quarters counts
    for i, fye in enumerate(a_cols):
        year, q4 = _value(a_rev, fye), _value(q_rev, fye)
        if year is None or year == 0 or q4 is None:
            continue
        q3, q2 = quarter_before(fye, 3), quarter_before(fye, 6)
        if q3 is None:
            continue  # nothing to tell a standalone Q4 from a full-year figure
        if cols and fye < cols[-1] - pd.Timedelta(days=12):
            return set()  # the latest evaluable year ends before the quarters being summed
        lo, hi = YEAR_LENGTH_DAYS
        if i + 1 < len(a_cols) and not lo <= (fye - a_cols[i + 1]).days <= hi:
            return set()  # stub year after a fiscal-year change: no reliable evidence
        found: set[int] = set()
        v3 = float(q_rev[q3])
        v2 = float(q_rev[q2]) if q2 is not None else None
        if near(q4, year) and out_of_line(q4, [v3] + ([v2] if v2 is not None else [])):
            found.add(0)
        if near(v3 + q4, year) and out_of_line(v3, [q4]):
            found.add(3)
        if v2 is not None and near(v2 + v3 + q4, year) and out_of_line(v2, [v3, q4]):
            found.add(6)
        return found
    return set()


def _last_four_quarters(q_income: pd.DataFrame | None) -> list[pd.Timestamp] | None:
    rev = revenue_row(q_income)
    if rev is None:
        return None
    cols = [c for c in _sorted_cols(q_income) if _is_num(rev.get(c))][:4]
    if len(cols) < 4:
        return None
    lo, hi = QUARTER_GAP_DAYS
    for newer, older in zip(cols, cols[1:]):
        if not lo <= (newer - older).days <= hi:
            return None  # missing quarter or semi-annual reporting
    return cols


def _uses_cumulative_quarter(cols: list[pd.Timestamp], q_income, a_income) -> bool:
    """True if any of the chosen quarters sits in a column found to hold year-to-date figures."""
    offsets = _cumulative_quarters(q_income, a_income, cols)
    a_cols = _sorted_cols(a_income)
    if not offsets or not a_cols:
        return False
    fye_month = a_cols[0].month
    return any((fye_month - c.month) % 12 in offsets for c in cols)


def build_ltm(q_income, q_cashflow, a_income, a_cashflow) -> _Flows:
    """LTM = sum of the last 4 reported quarters; fallback = latest fiscal year."""
    q_cols = _last_four_quarters(q_income)
    a_rev = revenue_row(a_income)
    a_cols = [c for c in _sorted_cols(a_income) if a_rev is not None and _is_num(a_rev.get(c))]

    out = _Flows()
    # Year-to-date figures in the quarterly columns cannot be summed: use the fiscal year instead.
    cumulative = q_cols is not None and _uses_cumulative_quarter(q_cols, q_income, a_income)
    if cumulative:
        q_cols = None
    use_quarters = q_cols is not None and (not a_cols or q_cols[0] >= a_cols[0])

    if use_quarters:
        inc, cf, cols = q_income, q_cashflow, q_cols
        out.basis = f"Sum of last 4 quarters ({cols[-1].date():%b-%Y} to {cols[0].date():%b-%Y})"
    elif a_cols:
        inc, cf, cols = a_income, a_cashflow, a_cols[:1]
        out.basis = f"Latest fiscal year ending {cols[0].date()}"
        out.warnings.append(
            "LTM uses the latest fiscal year: the quarterly columns hold year-to-date (cumulative) figures"
            if cumulative else
            "LTM uses the latest fiscal year: 4 consecutive quarters were not available")
    else:
        out.warnings.append("No income statement data: LTM revenue/EBITDA/EBIT/net income unavailable")
        return out

    out.period_end = cols[0].date()

    def total(series: pd.Series | None, label: str) -> float | None:
        if series is None:
            out.warnings.append(f"LTM {label} not reported")
            return None
        vals = [_value(series, c) for c in cols]
        if any(v is None for v in vals):
            out.warnings.append(f"LTM {label} missing for at least one period")
            return None
        return float(sum(vals))

    out.revenue = total(revenue_row(inc), "revenue")
    out.ebit = total(_row(inc, OPERATING_INCOME_ROWS), "operating income (EBIT)")
    out.net_income = total(_row(inc, NET_INCOME_ROWS), "net income")

    out.d_and_a = _d_and_a(cf, inc, cols, use_quarters, out.warnings)
    _flag_one_off_profit(inc, cols, use_quarters, out.warnings)
    return out


def _flag_one_off_profit(inc, cols, quarterly: bool, warnings: list[str]) -> None:
    """Flag (never correct) periods where operating income is larger than gross profit.

    Operating income = gross profit - operating expenses, so with positive operating expenses it
    cannot exceed gross profit. When it does, a gain (asset or business disposal, a reversal,
    a subsidy) is almost certainly booked inside operating income, and LTM EBIT / EBITDA are
    inflated by it. LTM stays "as reported"; the reader is told to look.

    The excess must be at least 2% of that period's revenue. Below that it is the usual noise of
    Yahoo's gross profit line (equity-method income or other operating income sitting under
    operating income: Lockheed Martin differs by 0.0-0.2% of revenue) and not a one-off gain.
    """
    gp, oi, rev = _row(inc, GROSS_PROFIT_ROWS), _row(inc, OPERATING_INCOME_ROWS), revenue_row(inc)
    if gp is None or oi is None:
        return
    for c in cols:
        g, o, r = _value(gp, c), _value(oi, c), _value(rev, c)
        if g is not None and o is not None and g > 0 and o > 0 and o - g > ONE_OFF_MIN_EXCESS * (r or 0):
            label = f"the quarter ending {c.date():%b-%Y}" if quarterly \
                else f"the fiscal year ending {c.date():%b-%Y}"
            warnings.append(f"Operating income exceeds gross profit in {label}: "
                            f"a one-off item is likely inside LTM EBIT")


def ebitda_margin_flag(ebitda: float | None, revenue: float | None, provider_margin: Any) -> str | None:
    """Flag when our LTM EBITDA margin is far from the provider's own summary margin.

    Both come from the same filings, so a wide gap means something in our build (one-offs in
    operating income, non-cash items such as content amortisation inside D&A, revenue that
    includes pass-through cost reimbursements) is not what a reader would assume. Nothing is
    changed; the figures are only shown with the reason to check them. Companies without an
    EBITDA (banks, insurers) or without a provider margin are never flagged.
    """
    # Yahoo fills 0.0 where it has no margin (banks, brokers, holding companies): treat as missing.
    if not (_is_num(ebitda) and _is_num(revenue) and revenue > 0 and _is_num(provider_margin)
            and provider_margin != 0):
        return None
    ours = ebitda / revenue
    if abs(ours - provider_margin) <= EBITDA_MARGIN_GAP:
        return None
    return (f"LTM EBITDA margin ({ours:.0%}) differs from the provider's summary margin "
            f"({provider_margin:.0%}) by {abs(ours - provider_margin) * 100:.0f} points: "
            f"check for one-offs or non-cash items in D&A")


def _d_and_a(cf, inc, cols, quarterly: bool, warnings: list[str]) -> float | None:
    """D&A per period from the cash flow statement, else the income statement.

    If exactly ONE quarter is missing (the cash flow statement often lags a quarter, e.g. GM), it is
    estimated as the average of the other three: D&A is stable quarter to quarter, and dropping
    EBITDA entirely would lose the company from the most important multiple. Flagged.
    """
    cf_s, is_s = _row(cf, DA_CASHFLOW_ROWS), _row(inc, DA_INCOME_ROWS)
    vals = [_value(cf_s, c) if _value(cf_s, c) is not None else _value(is_s, c) for c in cols]
    missing = [c for c, v in zip(cols, vals) if v is None]
    if not missing:
        return float(sum(vals))
    if quarterly and len(missing) == 1:
        known = [v for v in vals if v is not None]
        est = sum(known) / len(known)
        warnings.append(f"D&A for quarter ending {missing[0].date()} not reported: estimated as the "
                        f"average of the other three quarters")
        return float(sum(known) + est)
    warnings.append("LTM D&A missing for at least one period")
    return None


@dataclass
class _Balance:
    as_of: date | None = None
    total_debt: float | None = None
    lease_liabilities: float | None = None
    cash_and_equivalents: float | None = None
    short_term_investments: float | None = None
    cash: float | None = None
    minority_interest: float | None = None
    preferred_equity: float | None = None
    ordinary_shares: float | None = None
    warnings: list[str] = field(default_factory=list)


_BS_ANCHORS = ("Total Debt", "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")


_DEBT_ROWS = ("Total Debt", "Current Debt And Capital Lease Obligation", "Current Debt",
              "Long Term Debt And Capital Lease Obligation", "Long Term Debt")
_CASH_ROWS = ("Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")


def _has(df: pd.DataFrame, col, rows: tuple[str, ...]) -> bool:
    return any(_value(_row(df, (r,)), col) is not None for r in rows)


def _latest_bs_col(df: pd.DataFrame | None, complete: bool) -> pd.Timestamp | None:
    """Latest period with data. complete=True: debt AND cash both reported in that period."""
    if df is None:
        return None
    for c in _sorted_cols(df):
        if complete and _has(df, c, _DEBT_ROWS) and _has(df, c, _CASH_ROWS):
            return c
        if not complete and _has(df, c, _BS_ANCHORS):
            return c
    return None


def build_balance_sheet(q_balance, a_balance) -> _Balance:
    """Most recent COMPLETE balance sheet (debt and cash in the same period), quarterly or annual.

    Yahoo sometimes publishes a half-filled latest quarter (Honda Sep-26: cash but no debt). Taking
    it would set debt to 0; instead we use the latest period with both, and flag the older date.
    """
    candidates = [(c, df) for df in (q_balance, a_balance) if (c := _latest_bs_col(df, complete=True)) is not None]
    latest_any = [c for df in (q_balance, a_balance) if (c := _latest_bs_col(df, complete=False)) is not None]
    if not candidates:  # no period with both: fall back to the latest period with anything (debt-free firms)
        candidates = [(c, df) for df in (q_balance, a_balance) if (c := _latest_bs_col(df, complete=False)) is not None]
    if not candidates:
        b = _Balance()
        b.warnings.append("Incomplete financials: no balance sheet, EV unavailable")
        return b
    col, df = max(candidates, key=lambda x: x[0])

    def get(*rows: str) -> float | None:
        return _value(_row(df, rows), col)

    b = _Balance(as_of=col.date())
    if latest_any and max(latest_any) > col:
        b.warnings.append(f"Latest balance sheet ({max(latest_any).date()}) incomplete in data source: "
                          f"using {col.date()}")

    b.total_debt = get("Total Debt")
    if b.total_debt is None:
        parts = [get("Current Debt And Capital Lease Obligation", "Current Debt"),
                 get("Long Term Debt And Capital Lease Obligation", "Long Term Debt")]
        if all(p is not None for p in parts):
            b.total_debt = sum(p for p in parts if p is not None)
        else:
            b.warnings.append("Total debt not reported")

    b.lease_liabilities = get("Capital Lease Obligations")
    if b.lease_liabilities is None:
        parts = [get("Current Capital Lease Obligation"), get("Long Term Capital Lease Obligation")]
        if all(p is not None for p in parts):
            b.lease_liabilities = sum(p for p in parts if p is not None)

    b.cash_and_equivalents = get("Cash And Cash Equivalents")
    b.short_term_investments = get("Other Short Term Investments")
    b.cash = get("Cash Cash Equivalents And Short Term Investments")
    if b.cash is None:
        if b.cash_and_equivalents is not None:
            b.cash = (b.cash_and_equivalents or 0.0) + (b.short_term_investments or 0.0)
        else:
            b.warnings.append("Cash not reported")
    elif b.short_term_investments is None and b.cash_and_equivalents is not None:
        b.short_term_investments = b.cash - b.cash_and_equivalents

    b.minority_interest = get("Minority Interest")
    if b.minority_interest is None:
        b.warnings.append("Minority interest not reported")

    b.preferred_equity = get("Preferred Stock", "Preferred Stock Equity")
    if b.preferred_equity is None:
        b.warnings.append("Preferred equity not reported")

    b.ordinary_shares = get("Ordinary Shares Number", "Share Issued")
    return b


@dataclass
class _Ntm:
    revenue: float | None = None
    eps: float | None = None
    currency: str | None = None
    basis: str = "Not available"
    warnings: list[str] = field(default_factory=list)


def _estimate(df: pd.DataFrame | None, period: str) -> tuple[float | None, int | None, str | None]:
    if df is None or period not in df.index:
        return None, None, None
    row = df.loc[period]
    avg = row.get("avg")
    n = row.get("numberOfAnalysts")
    ccy = row.get("currency") if "currency" in row.index else None
    return (float(avg) if _is_num(avg) else None,
            int(n) if _is_num(n) else None,
            ccy if isinstance(ccy, str) else None)


def ntm_weights(fy0_end: date, data_date: date) -> tuple[float, float]:
    """Share of the next 12 months that falls in the current FY (w0) vs the next FY (w1).

    Example: FY ends 31-Dec, data date 30-Sep -> 3 months left -> NTM = 25% FY0 + 75% FY1.
    """
    w0 = (fy0_end - data_date).days / 365.0
    w0 = min(max(w0, 0.0), 1.0)
    return w0, 1.0 - w0


def build_ntm(revenue_est, earnings_est, fy0_end: date | None, data_date: date) -> _Ntm:
    """NTM = time-weighted blend of current-FY and next-FY consensus (mean) estimates."""
    out = _Ntm()
    if fy0_end is None:
        out.warnings.append("Fiscal year end unknown: NTM estimates not computed")
        return out

    w0, w1 = ntm_weights(fy0_end, data_date)
    if fy0_end < data_date:
        out.warnings.append(f"Current FY ({fy0_end}) already ended but estimates not rolled: NTM uses next FY only")

    def blend(df) -> tuple[float | None, int | None, str | None]:
        v0, n0, c0 = _estimate(df, "0y")
        v1, n1, c1 = _estimate(df, "+1y")
        if (w0 > 0 and v0 is None) or (w1 > 0 and v1 is None):
            return None, None, c0 or c1
        val = (w0 * v0 if w0 > 0 else 0.0) + (w1 * v1 if w1 > 0 else 0.0)
        return val, min(n for n in (n0, n1) if n is not None) if (n0 or n1) else None, c0 or c1

    rev, n_rev, ccy_rev = blend(revenue_est)
    eps, n_eps, ccy_eps = blend(earnings_est)

    out.currency = ccy_rev or ccy_eps
    if eps is not None and ccy_eps and out.currency and ccy_eps != out.currency:
        out.warnings.append(f"EPS estimates in {ccy_eps} but revenue estimates in {out.currency}: NTM EPS dropped")
        eps = None
    out.revenue, out.eps = rev, eps
    if rev is None:
        out.warnings.append("NTM revenue consensus not available")
    if eps is None:
        out.warnings.append("NTM EPS consensus not available")

    fy1_end = fy0_end + timedelta(days=365)
    n = min(x for x in (n_rev, n_eps) if x is not None) if (n_rev or n_eps) else None
    out.basis = (
        f"{w0:.0%} FY{fy0_end:%b-%Y}E + {w1:.0%} FY{fy1_end:%b-%Y}E consensus mean"
        + (f" (min {n} analysts)" if n else "")
    )
    return out


def normalize_yfinance(raw: RawCompanyData, source: str = "yfinance") -> CompanyData:
    """Turn a raw yfinance payload into a clean CompanyData (native currencies, full units)."""
    info = raw.info
    f = raw.frames
    warnings: list[str] = []

    # --- Currencies (minor units like GBp -> GBP) -------------------------------------------
    raw_price_ccy = info.get("currency")
    if not raw_price_ccy:
        raise DataFetchError(f"{raw.ticker}: trading currency unknown")
    price_ccy, price_factor = normalize_currency(raw_price_ccy)
    fin_ccy, fin_factor = normalize_currency(info.get("financialCurrency") or raw_price_ccy)
    if fin_ccy != price_ccy:
        warnings.append(f"Shares trade in {price_ccy} but financials are reported in {fin_ccy}")

    # --- Price, shares, market cap ----------------------------------------------------------
    price = _first(info, "currentPrice", "regularMarketPrice", "previousClose")
    if not _is_num(price) or price <= 0:
        raise DataFetchError(f"{raw.ticker}: no share price")
    price = float(price) * price_factor

    bs = build_balance_sheet(f.get("q_balance"), f.get("a_balance"))
    # Yahoo's sharesOutstanding covers only the LISTED share class (Alphabet class A, BYD H shares);
    # impliedSharesOutstanding is the total across classes. Market cap must cover all equity (D-007).
    listed, total_shares = info.get("sharesOutstanding"), info.get("impliedSharesOutstanding")
    if _is_num(listed) and _is_num(total_shares) and total_shares > listed * (1 + MULTI_CLASS_TOLERANCE):
        shares = total_shares
        warnings.append(
            f"Multiple share classes: market cap uses {total_shares / 1e6:,.0f}m shares across all classes "
            f"(listed line {listed / 1e6:,.0f}m) valued at this line's price; check class price differences"
        )
    else:
        shares = _first(info, "sharesOutstanding", "impliedSharesOutstanding")
    if shares is None:
        shares = bs.ordinary_shares
        warnings.append("Shares outstanding taken from latest balance sheet")
    if not _is_num(shares) or shares <= 0:
        raise DataFetchError(f"{raw.ticker}: shares outstanding unavailable")
    shares = float(shares)
    market_cap = price * shares

    # Yahoo reports marketCap in the MAJOR unit even for pence-quoted shares (HSBA.L: GBP, not GBp).
    provider_mcap = info.get("marketCap")
    provider_mcap = float(provider_mcap) if _is_num(provider_mcap) else None
    if provider_mcap and abs(market_cap / provider_mcap - 1) > 0.05:
        warnings.append(
            f"Computed market cap differs from provider's by {market_cap / provider_mcap - 1:+.0%} "
            "(check share classes / ADR ratio)"
        )

    # --- Dates --------------------------------------------------------------------------------
    data_date = _ts_to_date(info.get("regularMarketTime"), info.get("exchangeTimezoneName"))
    if data_date is None or _first(info, "currentPrice", "regularMarketPrice") is None:
        raise DataFetchError(f"{raw.ticker}: incomplete quote, price date unavailable")
    last_fye = _ts_to_date(info.get("lastFiscalYearEnd"))
    next_fye = _ts_to_date(info.get("nextFiscalYearEnd"))
    if next_fye is None and last_fye is not None:
        next_fye = last_fye + timedelta(days=365)
    fy_ref = last_fye or next_fye
    fiscal_year_end = fy_ref.strftime("%B") if fy_ref else None

    # --- Financial statements -----------------------------------------------------------------
    ltm = build_ltm(f.get("q_income"), f.get("q_cashflow"), f.get("a_income"), f.get("a_cashflow"))
    warnings += bs.warnings + ltm.warnings
    if ltm.period_end and (data_date - ltm.period_end).days > STALE_LTM_DAYS:
        warnings.append(f"Latest financials are stale (period ending {ltm.period_end})")

    def fin(v: float | None) -> float | None:
        return None if v is None else v * fin_factor

    margin_flag = ebitda_margin_flag(ltm.ebitda, ltm.revenue, info.get("ebitdaMargins"))
    if margin_flag:
        warnings.append(margin_flag)

    # --- Estimates ------------------------------------------------------------------------------
    ntm = build_ntm(f.get("revenue_estimate"), f.get("earnings_estimate"), next_fye, data_date)
    warnings += ntm.warnings
    est_ccy, est_factor = normalize_currency(ntm.currency) if ntm.currency else (fin_ccy, fin_factor)
    if ntm.revenue is None and ntm.eps is None:
        est_ccy = None
    elif est_ccy != fin_ccy:
        warnings.append(f"Consensus estimates are in {est_ccy}, financials in {fin_ccy}")
    eps_ntm = ntm.eps * est_factor if ntm.eps is not None else None
    revenue_ntm = ntm.revenue * est_factor if ntm.revenue is not None else None
    net_income_ntm = eps_ntm * shares if eps_ntm is not None else None

    # --- Sanity flags -----------------------------------------------------------------------------
    debt = fin(bs.total_debt)
    if debt and market_cap and fin_ccy == price_ccy and debt > market_cap:
        warnings.append(
            "Total debt exceeds market cap: check for captive finance / financial-services debt"
        )

    return CompanyData(
        ticker=raw.ticker,
        name=_first(info, "longName", "shortName") or raw.ticker,
        country=info.get("country"),
        exchange=info.get("exchange"),
        sector=info.get("sector"),
        industry=info.get("industry"),
        price_currency=price_ccy,
        financial_currency=fin_ccy,
        estimates_currency=est_ccy,
        price=price,
        shares_outstanding=shares,
        market_cap=market_cap,
        provider_market_cap=provider_mcap,
        balance_sheet_date=bs.as_of,
        total_debt=debt,
        lease_liabilities=fin(bs.lease_liabilities),
        cash_and_equivalents=fin(bs.cash_and_equivalents),
        short_term_investments=fin(bs.short_term_investments),
        cash=fin(bs.cash),
        minority_interest=fin(bs.minority_interest),
        preferred_equity=fin(bs.preferred_equity),
        ltm_period_end=ltm.period_end,
        ltm_basis=ltm.basis,
        revenue_ltm=fin(ltm.revenue),
        ebitda_ltm=fin(ltm.ebitda),
        ebit_ltm=fin(ltm.ebit),
        d_and_a_ltm=fin(ltm.d_and_a),
        net_income_ltm=fin(ltm.net_income),
        ntm_basis=ntm.basis,
        revenue_ntm=revenue_ntm,
        ebitda_ntm=None,  # not available from yfinance (see DECISIONS.md)
        ebit_ntm=None,
        net_income_ntm=net_income_ntm,
        eps_ntm=eps_ntm,
        fiscal_year_end=fiscal_year_end,
        last_fiscal_year_end=last_fye,
        data_date=data_date,
        fetched_at=raw.fetched_at,
        source=source,
        warnings=tuple(warnings),
        revenue_growth=float(info["revenueGrowth"]) if _is_num(info.get("revenueGrowth")) else None,
        **ownership_fields(info),
        minority_income_share=minority_income_share(f.get("a_income")),
    )


def minority_income_share(a_income: pd.DataFrame | None) -> float | None:
    """Share of the latest fiscal year's consolidated net income that belongs to minority shareholders.

    Consolidated net income (before minorities) is split between the listed company's own
    shareholders and the minority shareholders of its subsidiaries. A high share (Christian Dior SE:
    59%, because it owns 41% of LVMH but consolidates all of it) means the listed company owns well
    under the whole of the business in its accounts. None when the statement lacks the two lines or
    the year was loss-making (a share of a loss says nothing).
    """
    cols = _sorted_cols(a_income)
    total = _row(a_income, ("Net Income Including Noncontrolling Interests",))
    minorities = _row(a_income, ("Minority Interests",))
    if not cols or total is None or minorities is None:
        return None
    for col in sorted(cols, reverse=True):                  # latest year with both figures
        t, m = _value(total, col), _value(minorities, col)
        if t is not None and m is not None:
            # Yahoo shows the minorities' share as a negative number (a deduction from net income)
            return None if t <= 0 else max(0.0, min(1.0, -m / t))
    return None


SHARE_CLASS_TOLERANCE = 0.25   # provider mcap vs price x listed shares: a larger gap needs an explanation
RECONCILE_TOLERANCE = 0.05     # price x total shares must match the provider's figure this closely
EXTREME_MCAP_GAP = 2.0         # unexplained gap of 2x or more either way: the size cannot be trusted
EXTREME_GROWTH = 1.0           # >100% YoY revenue growth


def reconcile_market_cap(provider_mcap: float | None, price: float | None, listed_shares: float | None,
                         total_shares: float | None) -> tuple[float | None, str | None, bool]:
    """Market cap for screening, checked against price x shares -> (market cap, flag, unreliable).

    Yahoo's ``sharesOutstanding`` counts only the listed line; ``impliedSharesOutstanding`` counts every
    share class (Alphabet A+C, a Chinese bank's A and H shares, a Swedish company's A and B shares).
    The comps value ALL classes at the listed line's price (D-007), so the screen must size a company
    the same way, or a peer could pass the size band on one number and be valued on another (D-054).

      1. provider figure within 25% of price x listed shares     -> provider figure, no flag
      2. else, provider figure = price x total shares (within 5%) -> the gap IS the other share classes:
                                                                     keep it (= price x total shares), say so
      3. else, unexplained gap below 2x                           -> price x listed shares (our own
                                                                     computation, as in the comps), flagged
      4. else (unexplained, 2x or more)                           -> unreliable: not scored, flagged
    Missing price or share count: nothing to check against, provider figure as is.
    """
    def ok(v) -> bool:
        return _is_num(v) and v > 0

    if not ok(provider_mcap):
        return None, None, False
    if not ok(price) or not ok(listed_shares):
        return float(provider_mcap), None, False
    listed = float(price) * float(listed_shares)
    ratio = provider_mcap / listed
    if abs(ratio - 1) <= SHARE_CLASS_TOLERANCE:
        return float(provider_mcap), None, False
    if ok(total_shares):
        total = float(price) * float(total_shares)
        if abs(provider_mcap / total - 1) <= RECONCILE_TOLERANCE:
            return total, (f"market cap covers all share classes ({ratio:.1f}x the listed line), each valued "
                           "at this line's price"), False
    if 1 / EXTREME_MCAP_GAP < ratio < EXTREME_MCAP_GAP:
        return listed, (f"provider market cap is {ratio:.1f}x price x shares and the share count does not "
                        "explain it: price x shares used"), False
    return float(provider_mcap), (f"market cap not reliable: provider figure is {ratio:.1f}x price x shares, "
                                  "unexplained by the share count; left out of the scoring"), True


def screening_from_info(ticker: str, info: dict[str, Any], source: str = "yfinance") -> ScreeningData:
    """Screening ratios from Yahoo's summary fields.

    Yahoo reports marketCap in the major currency unit even for pence-quoted shares, so only the
    currency code is normalized (GBp -> GBP), not the amount. A 0.0 EBITDA margin with no EBITDA
    (banks) means "not meaningful", not zero.
    """
    ccy = info.get("currency")
    mcap = info.get("marketCap")
    margin = info.get("ebitdaMargins")
    if not _is_num(info.get("ebitda")) or not _is_num(margin):
        margin = None
    growth = info.get("revenueGrowth")
    mcap = float(mcap) if _is_num(mcap) and mcap > 0 else None
    growth = float(growth) if _is_num(growth) else None

    flags = []
    unreliable = False
    price = _first(info, "currentPrice", "regularMarketPrice", "previousClose")
    if mcap and _is_num(price) and ccy:
        major_price = float(price) * normalize_currency(ccy)[1]      # pence -> pounds
        mcap, note, unreliable = reconcile_market_cap(mcap, major_price, info.get("sharesOutstanding"),
                                                      info.get("impliedSharesOutstanding"))
        if note:
            flags.append(note)
    if growth is not None and abs(growth) > EXTREME_GROWTH:
        flags.append(f"extreme revenue growth {growth:+.0%} (IPO / M&A / base effect?)")

    return ScreeningData(
        ticker=ticker.strip().upper(),
        name=_first(info, "longName", "shortName"),
        currency=normalize_currency(ccy)[0] if ccy else None,
        market_cap=mcap,
        revenue_growth=growth,
        ebitda_margin=float(margin) if margin is not None else None,
        source=source,
        flags=tuple(flags),
        size_unreliable=unreliable,
        **ownership_fields(info),
        revenue=float(info["totalRevenue"]) if _is_num(info.get("totalRevenue")) else None,
        ebitda=float(info["ebitda"]) if _is_num(info.get("ebitda")) else None,
        financial_currency=normalize_currency(fin)[0] if (fin := info.get("financialCurrency") or ccy) else None,
    )


def ownership_fields(info: dict[str, Any]) -> dict[str, Any]:
    """Who controls the company, as far as the provider says (used by comps.peers.ownership, D-065).

    insiders_held: Yahoo's share of the company held by insiders, which for a controlled company is
    mostly its parent or founding family (Hindustan Unilever 62%). parent_name: the parent the
    provider's business description names in its last sentence, if any.
    """
    from comps.peers.ownership import parent_from_description

    held = info.get("heldPercentInsiders")
    return {"insiders_held": float(held) if _is_num(held) and 0 <= held <= 1 else None,
            "parent_name": parent_from_description(info.get("longBusinessSummary"))}


# ============================================================================================
# Readable summary (for checking numbers against annual reports)
# ============================================================================================

def _m(v: float | None) -> str:
    return "n/a" if v is None else f"{v / 1e6:,.1f}"


def format_summary(native: CompanyData, converted: CompanyData | None = None) -> str:
    c, r = native, converted
    w = 92
    lines = ["=" * w,
             f"{c.name} ({c.ticker})  |  {c.country}  |  exchange {c.exchange}",
             f"Sector / industry: {c.sector} / {c.industry}",
             f"Price date: {c.data_date}   Fiscal year end: {c.fiscal_year_end} "
             f"(last FY ended {c.last_fiscal_year_end})   Source: {c.source}",
             f"Currencies: price {c.price_currency} | financials {c.financial_currency} | "
             f"estimates {c.estimates_currency}"]
    if r is not None and r.fx is not None:
        fx = r.fx
        lines.append(
            f"FX to {fx.reporting_currency} as of {fx.fx_date} (rate dates {', '.join(map(str, fx.rate_dates))}): "
            f"1 {fx.original_price_currency} = {fx.rate_price:.6g} {fx.reporting_currency}"
            + (f"; 1 {fx.original_financial_currency} = {fx.rate_financials:.6g}"
               if fx.original_financial_currency != fx.original_price_currency else "")
        )
    lines.append("-" * w)

    rc = r.fx.reporting_currency if r is not None and r.fx else None
    head_native = f"{c.financial_currency} m"
    lines.append(f"{'':44}{head_native:>22}" + (f"{rc + ' m':>22}" if rc else ""))

    def row(label: str, attr: str, fmt=_m, ccy_note: str = ""):
        v1 = fmt(getattr(c, attr))
        v2 = fmt(getattr(r, attr)) if r is not None else None
        lines.append(f"  {label + ccy_note:<42}{v1:>22}" + (f"{v2:>22}" if v2 is not None else ""))

    price_note = f" [{c.price_currency}]" if c.price_currency != c.financial_currency else ""
    lines.append("MARKET")
    row("Share price (per share)", "price", lambda v: "n/a" if v is None else f"{v:,.2f}", price_note)
    lines.append(f"  {'Shares outstanding (m, basic)':<42}{c.shares_outstanding / 1e6:>22,.1f}")
    row("Market cap = price x shares", "market_cap", ccy_note=price_note)
    row("  (provider market cap, check only)", "provider_market_cap", ccy_note=price_note)

    lines.append(f"BALANCE SHEET as of {c.balance_sheet_date}")
    row("Total debt (as reported)", "total_debt")
    row("  of which lease liabilities", "lease_liabilities")
    row("Cash & cash equivalents", "cash_and_equivalents")
    row("Short-term investments", "short_term_investments")
    row("Cash + short-term investments", "cash")
    row("Minority interest", "minority_interest")
    row("Preferred equity", "preferred_equity")

    lines.append(f"LTM: {c.ltm_basis}")
    row("Revenue", "revenue_ltm")
    row("EBITDA (= EBIT + D&A)", "ebitda_ltm")
    row("EBIT (= reported operating income)", "ebit_ltm")
    row("D&A", "d_and_a_ltm")
    row("Net income to common shareholders", "net_income_ltm")

    est_note = f" [{c.estimates_currency}]" if c.estimates_currency and c.estimates_currency != c.financial_currency else ""
    lines.append(f"NTM: {c.ntm_basis}")
    row("Revenue", "revenue_ntm", ccy_note=est_note)
    row("Net income (= NTM EPS x shares)", "net_income_ntm", ccy_note=est_note)
    row("EPS (per share)", "eps_ntm", lambda v: "n/a" if v is None else f"{v:,.2f}", est_note)
    lines.append(f"  {'EBITDA / EBIT':<42}{'n/a (not in yfinance)':>22}")

    if c.warnings:
        lines.append("WARNINGS")
        lines += [f"  ! {x}" for x in c.warnings]
    lines.append("=" * w)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    from comps.data.fx import DEFAULT_REPORTING_CURRENCY, FxError, convert_company

    p = argparse.ArgumentParser(description="Fetch and print normalized company data.")
    p.add_argument("tickers", nargs="+", help="e.g. AAPL RACE.MI 7203.T")
    p.add_argument("--currency", default=DEFAULT_REPORTING_CURRENCY, help="reporting currency (default USD)")
    p.add_argument("--refresh", action="store_true", help="ignore the cache and re-download")
    args = p.parse_args(argv)

    provider = YFinanceProvider()
    for t in args.tickers:
        try:
            company = provider.fetch(t, refresh=args.refresh)
        except DataFetchError as exc:
            print(f"ERROR {exc}")
            continue
        try:
            converted = convert_company(company, args.currency)
        except FxError as exc:
            print(f"FX ERROR {exc}")
            converted = None
        print(format_summary(company, converted))


if __name__ == "__main__":
    main()
