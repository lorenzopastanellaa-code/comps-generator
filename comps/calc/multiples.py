"""EV build-up, valuation multiples, NM handling, outlier flags, summary stats, implied valuation.

Pure functions on ``CompanyData`` (no network). All companies in one comps table must be in the
same currency: convert them first with ``comps.data.fx.convert_company``.

    Enterprise Value = Market cap + Total debt + Preferred equity + Minority interest - Cash
                       (cash = cash & equivalents + short-term investments, see D-009)

    EV / Revenue, EV / EBITDA, EV / EBIT   (LTM and NTM)   -> numerator EV
    P / E                                  (LTM and NTM)   -> numerator market cap (equity value)

Rules (see DECISIONS.md):
  * missing, zero or negative denominator -> "NM", never a number
  * negative EV or equity value -> "NM"
  * multiple above its outlier cap (e.g. EV/EBITDA > 100x) -> shown but flagged, and excluded
    from the summary statistics by default
  * summary stats (Max, 75th pct, Mean, Median, 25th pct, Min) exclude NM; percentiles use linear
    interpolation = Excel PERCENTILE.INC, so the Excel output reproduces them exactly

Run ``python -m comps.calc.multiples RACE.MI`` for a step-by-step EV walkthrough.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from comps.data.models import CompanyData

NM = "NM"


class CurrencyMismatchError(ValueError):
    """Raised when figures in different currencies would be added or divided."""


# ============================================================================================
# Configuration and multiple definitions
# ============================================================================================

@dataclass(frozen=True)
class MultipleSpec:
    key: str
    label: str
    family: str          # "EV/Revenue" | "EV/EBITDA" | "EV/EBIT" | "P/E"
    period: str          # "LTM" | "NTM"
    numerator: str       # "ev" | "equity"
    metric: str          # CompanyData attribute of the denominator
    metric_label: str


MULTIPLE_SPECS: tuple[MultipleSpec, ...] = (
    MultipleSpec("ev_revenue_ltm", "EV / LTM Revenue", "EV/Revenue", "LTM", "ev", "revenue_ltm", "LTM revenue"),
    MultipleSpec("ev_revenue_ntm", "EV / NTM Revenue", "EV/Revenue", "NTM", "ev", "revenue_ntm", "NTM revenue"),
    MultipleSpec("ev_ebitda_ltm", "EV / LTM EBITDA", "EV/EBITDA", "LTM", "ev", "ebitda_ltm", "LTM EBITDA"),
    MultipleSpec("ev_ebitda_ntm", "EV / NTM EBITDA", "EV/EBITDA", "NTM", "ev", "ebitda_ntm", "NTM EBITDA"),
    MultipleSpec("ev_ebit_ltm", "EV / LTM EBIT", "EV/EBIT", "LTM", "ev", "ebit_ltm", "LTM EBIT"),
    MultipleSpec("ev_ebit_ntm", "EV / NTM EBIT", "EV/EBIT", "NTM", "ev", "ebit_ntm", "NTM EBIT"),
    MultipleSpec("pe_ltm", "P / E LTM", "P/E", "LTM", "equity", "net_income_ltm", "LTM net income"),
    MultipleSpec("pe_ntm", "P / E NTM", "P/E", "NTM", "equity", "net_income_ntm", "NTM net income"),
)
SPECS_BY_KEY = {s.key: s for s in MULTIPLE_SPECS}

DEFAULT_OUTLIER_CAPS = {"EV/Revenue": 50.0, "EV/EBITDA": 100.0, "EV/EBIT": 100.0, "P/E": 100.0}


@dataclass(frozen=True)
class CompsConfig:
    include_leases: bool = True                 # lease liabilities count as debt (D-025)
    outlier_caps: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_OUTLIER_CAPS))
    exclude_outliers_from_stats: bool = True    # D-027


# ============================================================================================
# EV bridge
# ============================================================================================

@dataclass(frozen=True)
class EVBridge:
    """Market cap -> Enterprise value, every component visible."""

    currency: str
    market_cap: float
    total_debt: float              # debt included in EV (after the lease choice)
    lease_liabilities: float       # part of total_debt that is leases (0 if excluded / unknown)
    preferred_equity: float
    minority_interest: float
    cash: float                    # cash & equivalents + short-term investments
    flags: tuple[str, ...] = ()

    @property
    def enterprise_value(self) -> float:
        return self.market_cap + self.total_debt + self.preferred_equity + self.minority_interest - self.cash

    @property
    def net_debt(self) -> float:
        return self.total_debt - self.cash

    @property
    def equity_to_ev_bridge(self) -> float:
        """Everything added to equity value to reach EV (= EV - market cap)."""
        return self.total_debt + self.preferred_equity + self.minority_interest - self.cash


def company_currency(c: CompanyData) -> str:
    """The single currency all of a company's figures are in; raises if they are mixed."""
    ccys = {c.price_currency, c.financial_currency} | ({c.estimates_currency} if c.estimates_currency else set())
    if len(ccys) != 1:
        raise CurrencyMismatchError(
            f"{c.ticker}: price in {c.price_currency}, financials in {c.financial_currency}, estimates in "
            f"{c.estimates_currency}. Convert to one reporting currency first (comps.data.fx.convert_company)."
        )
    return ccys.pop()


def build_ev(c: CompanyData, config: CompsConfig | None = None) -> EVBridge:
    config = config or CompsConfig()
    ccy = company_currency(c)
    flags = []

    def item(value: float | None, label: str) -> float:
        if value is None:
            flags.append(f"{label} not available: assumed 0")
            return 0.0
        return float(value)

    debt = item(c.total_debt, "Total debt")
    leases = float(c.lease_liabilities or 0.0)
    if not config.include_leases and leases:
        debt -= leases
        flags.append(f"Lease liabilities of {leases / 1e6:,.1f}m excluded from debt")
        leases = 0.0
    cash = item(c.cash, "Cash")
    bridge = EVBridge(
        currency=ccy,
        market_cap=float(c.market_cap),
        total_debt=debt,
        lease_liabilities=leases,
        preferred_equity=item(c.preferred_equity, "Preferred equity"),
        minority_interest=item(c.minority_interest, "Minority interest"),
        cash=cash,
        flags=tuple(flags),
    )
    if bridge.enterprise_value <= 0:
        flags.append("Negative enterprise value (cash exceeds market cap + debt): EV multiples NM")
        bridge = EVBridge(**{**bridge.__dict__, "flags": tuple(flags)})
    return bridge


# ============================================================================================
# Multiples
# ============================================================================================

@dataclass(frozen=True)
class Multiple:
    value: float | None
    nm_reason: str | None = None
    outlier: bool = False

    @property
    def is_nm(self) -> bool:
        return self.value is None

    def display(self) -> str:
        if self.value is None:
            return NM
        return f"{self.value:.1f}x" + ("*" if self.outlier else "")


def compute_multiple(numerator: float | None, denominator: float | None, *,
                     metric_label: str = "denominator", numerator_label: str = "numerator",
                     outlier_cap: float | None = None) -> Multiple:
    if denominator is None:
        return Multiple(None, f"{metric_label} not available")
    if denominator == 0:
        return Multiple(None, f"{metric_label} is zero")
    if denominator < 0:
        return Multiple(None, f"negative {metric_label}")
    if numerator is None:
        return Multiple(None, f"{numerator_label} not available")
    if numerator <= 0:
        return Multiple(None, f"negative {numerator_label}")
    value = numerator / denominator
    return Multiple(value, None, outlier_cap is not None and value > outlier_cap)


@dataclass(frozen=True)
class CompanyComps:
    company: CompanyData
    bridge: EVBridge
    multiples: dict[str, Multiple]
    flags: tuple[str, ...]

    @property
    def ticker(self) -> str:
        return self.company.ticker


def compute_company(c: CompanyData, config: CompsConfig | None = None) -> CompanyComps:
    config = config or CompsConfig()
    bridge = build_ev(c, config)
    numerators = {"ev": (bridge.enterprise_value, "EV"), "equity": (bridge.market_cap, "equity value")}
    multiples, flags = {}, list(c.warnings) + list(bridge.flags)
    for s in MULTIPLE_SPECS:
        num, num_label = numerators[s.numerator]
        m = compute_multiple(num, getattr(c, s.metric), metric_label=s.metric_label,
                             numerator_label=num_label, outlier_cap=config.outlier_caps.get(s.family))
        multiples[s.key] = m
        if m.outlier:
            flags.append(f"{s.label} of {m.value:.1f}x above {config.outlier_caps[s.family]:.0f}x outlier cap")
    return CompanyComps(c, bridge, multiples, tuple(flags))


# ============================================================================================
# Summary statistics
# ============================================================================================

STAT_ROWS = ("max", "p75", "mean", "median", "p25", "min")
STAT_LABELS = {"max": "Max", "p75": "75th percentile", "mean": "Mean", "median": "Median",
               "p25": "25th percentile", "min": "Min"}


@dataclass(frozen=True)
class SummaryStats:
    n: int
    max: float | None = None
    p75: float | None = None
    mean: float | None = None
    median: float | None = None
    p25: float | None = None
    min: float | None = None
    excluded: tuple[str, ...] = ()       # "TICKER (reason)"

    def get(self, stat: str) -> float | None:
        return getattr(self, stat)


def summary_stats(values: list[float]) -> SummaryStats:
    """Stats over valid values. Percentiles = linear interpolation (Excel PERCENTILE.INC)."""
    if not values:
        return SummaryStats(n=0)
    a = np.asarray(values, dtype=float)
    return SummaryStats(
        n=len(a), max=float(a.max()), p75=float(np.percentile(a, 75)), mean=float(a.mean()),
        median=float(np.median(a)), p25=float(np.percentile(a, 25)), min=float(a.min()),
    )


def peer_stats(peers: list[CompanyComps], key: str, config: CompsConfig) -> SummaryStats:
    values, excluded = [], []
    for p in peers:
        m = p.multiples[key]
        if m.is_nm:
            excluded.append(f"{p.ticker} (NM: {m.nm_reason})")
        elif m.outlier and config.exclude_outliers_from_stats:
            excluded.append(f"{p.ticker} (outlier {m.value:.1f}x)")
        else:
            values.append(m.value)
    s = summary_stats(values)
    return SummaryStats(**{**s.__dict__, "excluded": tuple(excluded)})


# ============================================================================================
# Implied valuation of the target (25th percentile - median - 75th percentile)
# ============================================================================================

@dataclass(frozen=True)
class ImpliedValue:
    multiple: float
    enterprise_value: float
    equity_value: float
    share_price: float                 # reporting currency
    share_price_local: float | None    # target's trading currency (for comparison with the quote)


@dataclass(frozen=True)
class ImpliedValuation:
    key: str
    metric_value: float | None
    low: ImpliedValue | None           # 25th percentile multiple
    mid: ImpliedValue | None           # median multiple
    high: ImpliedValue | None          # 75th percentile multiple
    nm_reason: str | None = None


def implied_valuation(target: CompanyComps, stats: SummaryStats, key: str) -> ImpliedValuation:
    spec = SPECS_BY_KEY[key]
    metric = getattr(target.company, spec.metric)
    if metric is None or metric <= 0:
        reason = f"target {spec.metric_label} {'not available' if metric is None else 'negative or zero'}"
        return ImpliedValuation(key, metric, None, None, None, reason)
    if stats.n == 0:
        return ImpliedValuation(key, metric, None, None, None, "no valid peer multiples")

    b = target.bridge
    shares = target.company.shares_outstanding
    fx_price = target.company.fx.rate_price if target.company.fx else 1.0

    def at(multiple: float) -> ImpliedValue:
        if spec.numerator == "ev":
            ev = multiple * metric
            equity = ev - b.equity_to_ev_bridge
        else:
            equity = multiple * metric
            ev = equity + b.equity_to_ev_bridge
        price = equity / shares
        return ImpliedValue(multiple, ev, equity, price, price / fx_price if fx_price else None)

    return ImpliedValuation(key, metric, at(stats.p25), at(stats.median), at(stats.p75))


# ============================================================================================
# Comps table
# ============================================================================================

@dataclass(frozen=True)
class CompsResult:
    currency: str
    target: CompanyComps | None
    peers: tuple[CompanyComps, ...]
    stats: dict[str, SummaryStats]
    implied: dict[str, ImpliedValuation]
    config: CompsConfig

    def to_frame(self, include_target: bool = True) -> pd.DataFrame:
        """One row per company: EV bridge, metrics and multiples (NaN where NM)."""
        rows = list(self.peers) + ([self.target] if include_target and self.target else [])
        records = []
        for r in rows:
            c, b = r.company, r.bridge
            rec = {
                "ticker": c.ticker, "name": c.name, "role": "Target" if r is self.target else "Peer",
                "country": c.country,
                "original_currency": c.fx.original_financial_currency if c.fx else c.financial_currency,
                "fx_rate": c.fx.rate_financials if c.fx else 1.0,
                "price": c.price, "shares": c.shares_outstanding, "market_cap": b.market_cap,
                "total_debt": b.total_debt, "lease_liabilities": b.lease_liabilities,
                "preferred_equity": b.preferred_equity, "minority_interest": b.minority_interest,
                "cash": b.cash, "enterprise_value": b.enterprise_value,
            }
            for s in MULTIPLE_SPECS:
                rec[s.metric] = getattr(c, s.metric)
            for k, m in r.multiples.items():
                rec[k] = m.value if m.value is not None else np.nan
            rec["flags"] = "; ".join(r.flags)
            records.append(rec)
        return pd.DataFrame(records).set_index("ticker")

    def stats_frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            {k: [s.get(stat) for stat in STAT_ROWS] + [s.n] for k, s in self.stats.items()},
            index=[STAT_LABELS[x] for x in STAT_ROWS] + ["N"],
        )


def build_comps(peers: list[CompanyData], target: CompanyData | None = None,
                config: CompsConfig | None = None) -> CompsResult:
    config = config or CompsConfig()
    if not peers:
        raise ValueError("At least one peer is required")
    everyone = peers + ([target] if target else [])
    currencies = {company_currency(c) for c in everyone}
    if len(currencies) != 1:
        raise CurrencyMismatchError(
            f"Companies are in different currencies {sorted(currencies)}: convert all to one reporting currency"
        )
    tickers = [c.ticker for c in peers]
    if len(set(tickers)) != len(tickers):
        raise ValueError("Duplicate peer tickers")
    if target and target.ticker in tickers:
        raise ValueError(f"Target {target.ticker} is also in the peer list")

    peer_rows = tuple(compute_company(c, config) for c in peers)
    target_row = compute_company(target, config) if target else None
    stats = {s.key: peer_stats(list(peer_rows), s.key, config) for s in MULTIPLE_SPECS}
    implied = {k: implied_valuation(target_row, stats[k], k) for k in stats} if target_row else {}
    return CompsResult(currencies.pop(), target_row, peer_rows, stats, implied, config)


# ============================================================================================
# Readable output
# ============================================================================================

def _m(v: float | None) -> str:
    return "n/a" if v is None else f"{v / 1e6:,.1f}"


def format_ev_walkthrough(cc: CompanyComps) -> str:
    c, b = cc.company, cc.bridge
    fx, ccy, w = c.fx, b.currency, 96

    def line(label: str, value: str) -> str:
        return f"  {label:<62}{value:>18}"

    L = ["=" * w, f"EV WALKTHROUGH  {c.name} ({c.ticker})  |  {ccy} millions unless stated", "=" * w]
    if fx:
        L.append(f"FX: 1 {fx.original_financial_currency} = {fx.rate_financials:.6g} {ccy} "
                 f"(rate date {', '.join(map(str, fx.rate_dates))}), applied to every figure")
    L += [
        f"Price date {c.data_date} | balance sheet {c.balance_sheet_date} | LTM: {c.ltm_basis}",
        "",
        "STEP 1  Equity value (market capitalisation)",
        line(f"share price {c.price:,.2f} {ccy} x {c.shares_outstanding / 1e6:,.1f}m basic shares", _m(b.market_cap)),
        "",
        "STEP 2  Add the claims of other capital providers",
        line(f"+ total debt (incl. lease liabilities of {_m(b.lease_liabilities)})", _m(b.total_debt)),
        line("+ preferred equity", _m(b.preferred_equity)),
        line("+ minority (non-controlling) interest", _m(b.minority_interest)),
        "",
        "STEP 3  Subtract non-operating cash",
        line("- cash & equivalents + short-term investments", _m(-b.cash)),
        "  " + "-" * (w - 2),
        line("= ENTERPRISE VALUE", _m(b.enterprise_value)),
        f"    net debt {_m(b.net_debt)}; EV / market cap {b.enterprise_value / b.market_cap:.2f}x",
        "",
        "STEP 4  Multiples (numerator / denominator)",
    ]
    for s in MULTIPLE_SPECS:
        m = cc.multiples[s.key]
        num = b.enterprise_value if s.numerator == "ev" else b.market_cap
        den = getattr(c, s.metric)
        calc = f"{_m(num)} / {_m(den)}" if den is not None else "-"
        right = m.display() if not m.is_nm else f"NM ({m.nm_reason})"
        L.append(f"  {s.label:<18}{calc:>30}   = {right}")
    if cc.flags:
        L += ["", "FLAGS"] + [f"  ! {f}" for f in cc.flags]
    L.append("=" * w)
    return "\n".join(L)


def main(argv: list[str] | None = None) -> None:
    from comps.data.fetch import fetch_company
    from comps.data.fx import convert_company

    p = argparse.ArgumentParser(description="Step-by-step EV build-up and multiples for one or more tickers.")
    p.add_argument("tickers", nargs="+")
    p.add_argument("--currency", default="USD")
    p.add_argument("--exclude-leases", action="store_true")
    args = p.parse_args(argv)
    cfg = CompsConfig(include_leases=not args.exclude_leases)
    for t in args.tickers:
        c = convert_company(fetch_company(t), args.currency)
        print(format_ev_walkthrough(compute_company(c, cfg)))


if __name__ == "__main__":
    main()
