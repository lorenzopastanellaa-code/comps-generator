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
  * multiple above its outlier cap (e.g. EV/EBITDA > 50x) -> shown but flagged, and excluded
    from the summary statistics by default
  * captive-finance companies (captive_finance.yaml): EV multiples shown but flagged and excluded
    from the statistics, because consolidated EV includes the finance arm's debt (D-047)
  * holding structures (minorities own a large part of the consolidated business, or the company
    reports the same business as another company in the table): EV multiples shown but flagged and
    excluded, because EV counts the minorities at book value (D-065)
  * NTM consensus on a different basis from the LTM accounts (NTM revenue far from LTM revenue and
    not explained by the company's reported growth, e.g. an acquisition already in the consensus):
    EV / NTM multiples shown but flagged and excluded; P/E NTM still counts (D-066)
  * sanity check: if the implied price at the peer median is more than 50% away from the market
    price, the peer set may not be comparable (D-046)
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

DEFAULT_OUTLIER_CAPS = {"EV/Revenue": 50.0, "EV/EBITDA": 50.0, "EV/EBIT": 100.0, "P/E": 100.0}


@dataclass(frozen=True)
class CompsConfig:
    include_leases: bool = True                 # lease liabilities count as debt (D-025)
    outlier_caps: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_OUTLIER_CAPS))
    exclude_outliers_from_stats: bool = True    # D-027
    # ticker -> captive finance arm; their EV multiples are excluded from the statistics (D-047)
    ev_stats_exclusions: dict[str, str] = field(default_factory=lambda: _default_captive_finance())
    sanity_threshold: float = 0.50              # D-046: flag implied vs market price gaps above 50%
    # D-066: NTM revenue / LTM revenue outside this band (stretched by the company's own reported growth)
    # means the consensus is on a different basis from the accounts; None switches the check off.
    ntm_basis_band: tuple[float, float] | None = (0.7, 1.5)
    # D-065: a holding structure = minority interest (book) of at least this share of market cap AND
    # minorities taking at least this share of the latest year's net income. Both, so that one odd year
    # or one large partly-owned subsidiary is not enough.
    holding_nci_to_market_cap: float = 0.30
    holding_minority_income_share: float = 0.40


def _default_captive_finance() -> dict[str, str]:
    from comps.reference import captive_finance
    return dict(captive_finance())


# ============================================================================================
# EV bridge
# ============================================================================================

@dataclass(frozen=True)
class EVBridge:
    """Market cap -> Enterprise value, every component visible."""

    currency: str
    market_cap: float
    total_debt: float | None              # debt included in EV (after the lease choice)
    lease_liabilities: float | None       # part of total_debt that is leases (0 if excluded, None if unknown)
    preferred_equity: float | None
    minority_interest: float | None
    cash: float | None                    # cash & equivalents + short-term investments
    flags: tuple[str, ...] = ()

    @property
    def enterprise_value(self) -> float | None:
        bridge = self.equity_to_ev_bridge
        return None if bridge is None else self.market_cap + bridge

    @property
    def net_debt(self) -> float | None:
        return None if self.total_debt is None or self.cash is None else self.total_debt - self.cash

    @property
    def equity_to_ev_bridge(self) -> float | None:
        """Everything added to equity value to reach EV (= EV - market cap)."""
        if self.net_debt is None:
            return None
        return self.net_debt + (self.preferred_equity or 0) + (self.minority_interest or 0)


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

    def item(value: float | None, label: str) -> float | None:
        if value is None:
            effect = "EV unavailable" if label in ("Total debt", "Cash") else "omitted from EV"
            flags.append(f"{label} not available, {effect}")
            return None
        return float(value)

    debt = item(c.total_debt, "Total debt")
    leases = c.lease_liabilities
    if not config.include_leases and leases and debt is not None:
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
    if bridge.enterprise_value is not None and bridge.enterprise_value <= 0:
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
    excluded: str | None = None     # other reason the value is left out of the statistics (captive finance,
                                    # holding structure, NTM consensus on a different basis)
    mark: str = "†"                 # footnote sign shown after an excluded value

    @property
    def is_nm(self) -> bool:
        return self.value is None

    @property
    def in_stats(self) -> bool:
        return self.value is not None and not self.outlier and self.excluded is None

    def display(self) -> str:
        if self.value is None:
            return NM
        return f"{self.value:.1f}x" + ("*" if self.outlier else "") + (self.mark if self.excluded else "")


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


NTM_MARK = "§"      # EV / NTM multiple left out: consensus on a different basis from the accounts
EV_MARK = "†"       # EV multiple left out: consolidated EV is not comparable (captive finance, holding)


def ntm_basis_gap(c: CompanyData, band: tuple[float, float] | None) -> str | None:
    """Is the NTM consensus on a different basis from the LTM accounts? Plain-words reason, or None.

    NTM revenue should be LTM revenue plus a year of growth. When it is far away (outside `band`,
    0.7x-1.5x by default) the usual cause is that the two are not the same business: analysts already
    include an announced acquisition, or exclude a business being sold or spun off, or the provider
    defines revenue differently for the two (gross vs net for exchanges and asset managers). EV is built
    from today's balance sheet, so EV / NTM revenue then divides two different companies.

    Fast growers are not caught: the band is stretched by the growth the company has ALREADY reported
    (latest quarter, year on year). A chip maker growing 100% a year may well have NTM revenue at 2x
    LTM; a household-products company with flat sales may not.
    """
    if band is None or c.revenue_ltm is None or c.revenue_ntm is None or c.revenue_ltm <= 0 or c.revenue_ntm <= 0:
        return None
    ratio = c.revenue_ntm / c.revenue_ltm
    g = c.revenue_growth
    momentum = 1.0 + g if g is not None and g > -1.0 else 1.0
    lo, hi = band[0] * min(1.0, momentum), band[1] * max(1.0, momentum)
    if lo <= ratio <= hi:
        return None
    # "+0%" / "-0%" would read like a typo: a change that rounds to zero is called flat.
    seen = ("" if g is None else " while the latest reported quarter was flat year on year" if abs(g) < 0.005
            else f" while the latest reported quarter grew {g:+.0%} year on year")
    return (f"NTM consensus revenue is {ratio:.1f}x LTM revenue{seen}: the consensus is on a different basis "
            f"from the accounts (an acquisition or disposal not yet in them, or a different revenue definition)")


def holding_structure(c: CompanyData, config: CompsConfig) -> str | None:
    """Does the listed company own well under the whole of the business it consolidates? Reason, or None.

    EV adds minority interest at BOOK value, while everything else in EV is at market value. When the
    minorities own a large part of the business (Christian Dior SE consolidates all of LVMH but owns
    41%), EV is far too low for the consolidated EBITDA and EV multiples look cheap for no real reason.
    Two conditions, both needed: minority interest of at least 30% of market cap, and minorities
    taking at least 40% of the latest year's net income.
    """
    share = c.minority_income_share
    if share is None or c.minority_interest is None or not c.market_cap or c.market_cap <= 0:
        return None
    weight = c.minority_interest / c.market_cap
    if weight >= config.holding_nci_to_market_cap and share >= config.holding_minority_income_share:
        return (f"holding structure: minority shareholders took {share:.0%} of the latest year's net income "
                f"and their book equity is {weight:.0%} of the market cap")
    return None


@dataclass(frozen=True)
class CompanyComps:
    company: CompanyData
    bridge: EVBridge
    multiples: dict[str, Multiple]
    flags: tuple[str, ...]
    holding: str | None = None        # why this is a holding structure, if it is one (D-065)
    ntm_basis: str | None = None      # why its NTM consensus is on a different basis, if it is (D-066)

    @property
    def ticker(self) -> str:
        return self.company.ticker


def compute_company(c: CompanyData, config: CompsConfig | None = None,
                    holding_of: str | None = None) -> CompanyComps:
    """EV bridge and multiples for one company. `holding_of` = name of another company in the same
    table that reports the same business (this one being the holding company), found by build_comps."""
    config = config or CompsConfig()
    bridge = build_ev(c, config)
    numerators = {"ev": (bridge.enterprise_value, "EV"), "equity": (bridge.market_cap, "equity value")}
    multiples, flags = {}, list(c.warnings) + list(bridge.flags)
    captive = config.ev_stats_exclusions.get(c.ticker.upper())
    if captive:
        flags.append(f"Captive finance ({captive}): consolidated EV includes the finance arm's debt, so EV "
                     f"multiples are overstated and excluded from the peer statistics; P/E still counts")
    holding = holding_structure(c, config)
    if holding_of:
        holding = (f"holding company of {holding_of}: both report the same revenue, so its business is its "
                   f"stake in that company")
    if holding:
        flags.append(f"{holding[0].upper()}{holding[1:]}. EV counts the minorities at book value, so EV multiples "
                     f"are understated and excluded from the peer statistics; P/E still counts")
    ntm = ntm_basis_gap(c, config.ntm_basis_band)
    if ntm:
        flags.append(f"{ntm}. EV / NTM multiples are excluded from the peer statistics; P/E NTM still counts "
                     f"(price and earnings are both per share)")
    for s in MULTIPLE_SPECS:
        num, num_label = numerators[s.numerator]
        m = compute_multiple(num, getattr(c, s.metric), metric_label=s.metric_label,
                             numerator_label=num_label, outlier_cap=config.outlier_caps.get(s.family))
        if s.numerator == "ev" and m.value is not None:
            # One reason is shown per value; a not-comparable EV comes before a not-comparable estimate.
            if captive:
                m = Multiple(m.value, None, m.outlier, f"captive finance ({captive})", EV_MARK)
            elif holding:
                m = Multiple(m.value, None, m.outlier, "holding structure", EV_MARK)
            elif ntm and s.period == "NTM":
                m = Multiple(m.value, None, m.outlier, "NTM consensus on a different basis", NTM_MARK)
        multiples[s.key] = m
        if m.outlier:
            flags.append(f"{s.label} of {m.value:.1f}x above {config.outlier_caps[s.family]:.0f}x outlier cap")
    return CompanyComps(c, bridge, multiples, tuple(flags), holding, ntm)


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
        elif m.excluded:
            excluded.append(f"{p.ticker} ({m.excluded})")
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
    enterprise_value: float | None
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
    if spec.numerator == "ev" and spec.period == "NTM" and target.ntm_basis:
        # The target's own NTM figure is not the business its balance sheet describes (D-066):
        # multiplying it by a peer multiple and subtracting today's net debt would mix two companies.
        return ImpliedValuation(key, metric, None, None, None,
                                "target's NTM consensus is on a different basis from its accounts")

    b = target.bridge
    if spec.numerator == "ev" and b.equity_to_ev_bridge is None:
        return ImpliedValuation(key, metric, None, None, None, "target debt or cash unavailable")
    shares = target.company.shares_outstanding
    fx_price = target.company.fx.rate_price if target.company.fx else 1.0

    def at(multiple: float) -> ImpliedValue:
        if spec.numerator == "ev":
            ev = multiple * metric
            equity = ev - b.equity_to_ev_bridge
        else:
            equity = multiple * metric
            ev = None if b.equity_to_ev_bridge is None else equity + b.equity_to_ev_bridge
        price = equity / shares
        return ImpliedValue(multiple, ev, equity, price, price / fx_price if fx_price else None)

    return ImpliedValuation(key, metric, at(stats.p25), at(stats.median), at(stats.p75))


@dataclass(frozen=True)
class SanityCheck:
    """Is the peer-implied value in the same ballpark as the market price? (D-046)

    central_price = median, across every multiple with a valid result, of the implied share price at
    the peer MEDIAN multiple (target's trading currency). One number that no single multiple drives.
    """
    central_price: float | None
    market_price: float | None
    gap: float | None               # central / market - 1
    threshold: float
    n_multiples: int

    @property
    def triggered(self) -> bool:
        return self.gap is not None and abs(self.gap) > self.threshold

    def message(self) -> str:
        if not self.triggered:
            return ""
        direction = "above" if self.gap > 0 else "below"
        return (f"Peer set may not be comparable: the median implied share price ({self.central_price:,.2f}) is "
                f"{abs(self.gap):.0%} {direction} the market price ({self.market_price:,.2f}). Check that the "
                f"peers share the target's business model, growth and margins before relying on this range.")


def sanity_check(target: CompanyComps | None, implied: dict[str, ImpliedValuation],
                 threshold: float = 0.50) -> SanityCheck:
    if target is None:
        return SanityCheck(None, None, None, threshold, 0)
    c = target.company
    market = c.price / c.fx.rate_price if c.fx and c.fx.rate_price else c.price
    prices = [iv.mid.share_price_local for iv in implied.values()
              if iv.mid is not None and iv.mid.share_price_local is not None]
    if not prices or not market:
        return SanityCheck(None, market, None, threshold, len(prices))
    central = float(np.median(prices))
    return SanityCheck(central, market, central / market - 1, threshold, len(prices))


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

    @property
    def sanity(self) -> SanityCheck:
        return sanity_check(self.target, self.implied, self.config.sanity_threshold)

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


HOLDING_PAIR_MIN_NCI = 0.10     # minority interest / market cap a holding company must at least show


def _holdings_in_table(companies: list[CompanyData]) -> dict[str, str]:
    """{holding's ticker: operating company's name} among the companies of one comps table."""
    from comps.peers.ownership import Party, find_holdings

    def party(c: CompanyData) -> Party:
        ccy = c.fx.original_financial_currency if c.fx else c.financial_currency
        return Party(c.ticker, c.name, c.country, revenue=c.revenue_ltm, ebitda=c.ebitda_ltm, currency=ccy,
                     market_cap=c.market_cap)

    by_ticker = {c.ticker: c for c in companies}
    out = {}
    for holder, other in find_holdings([party(c) for c in companies]).items():
        h = by_ticker[holder]
        # A holding that consolidates a listed company it only partly owns must carry that company's
        # other shareholders as minority interest. Without it the two are not holding and asset.
        if h.minority_interest and h.market_cap and h.minority_interest / h.market_cap >= HOLDING_PAIR_MIN_NCI:
            out[holder] = by_ticker[other].name
    return out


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

    # A company that reports the same business as another one in the table, and is worth less, is that
    # company's holding (D-065): its EV multiples are left out of the statistics.
    holdings = _holdings_in_table(everyone)
    peer_rows = tuple(compute_company(c, config, holdings.get(c.ticker)) for c in peers)
    target_row = compute_company(target, config, holdings.get(target.ticker)) if target else None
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
        line("- cash & equivalents + short-term investments", _m(-b.cash if b.cash is not None else None)),
        "  " + "-" * (w - 2),
        line("= ENTERPRISE VALUE", _m(b.enterprise_value)),
        f"    net debt {_m(b.net_debt)}; EV / market cap {b.enterprise_value / b.market_cap:.2f}x"
        if b.enterprise_value is not None else "    EV unavailable",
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
