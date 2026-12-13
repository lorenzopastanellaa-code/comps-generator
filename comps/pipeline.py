"""End-to-end run: ticker -> peers -> data -> FX -> multiples. Shared by the Excel export, CLI and UI.

Two steps, so a user can edit the peer list in between (Phase 5):
    select_peers(...)                -> ranked candidates (comps.peers.select)
    build_from_tickers(target, list) -> fetched, FX-converted, CompsResult
run_comps() chains both with the automatic top-N list.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from comps.calc.multiples import CompsConfig, CompsResult, build_comps
from comps.data.fetch import DataFetchError, DataProvider, YFinanceProvider
from comps.data.fx import DEFAULT_REPORTING_CURRENCY, FxError, FxProvider, YFinanceFxProvider, convert_company
from comps.data.models import CompanyData
from comps.peers.select import PeerConfig, PeerSelection, select_peers
from comps.peers.universe import Universe, load_universe
from comps.reference import CuratedPeers, curated_peers_for

PEER_SETS = ("default", "auto", "curated")


@dataclass
class CompsRun:
    result: CompsResult
    selection: PeerSelection | None
    failures: dict[str, str] = field(default_factory=dict)   # ticker -> reason it was dropped


@dataclass
class Services:
    """The swappable data layer in one place (D-001): replace these to use a paid provider."""

    provider: DataProvider
    fx_provider: FxProvider
    _universe: Universe | None = None

    @property
    def universe(self) -> Universe:
        if self._universe is None:
            self._universe = load_universe()
        return self._universe


def default_services() -> Services:
    return Services(YFinanceProvider(), YFinanceFxProvider())


def resolve_curated(ticker: str, peer_set: str = "default") -> CuratedPeers | None:
    """Which peer set to use (D-045).

    default -> the curated set if peers_overrides.yaml has one for this ticker, else the automatic screen
    auto    -> always the automatic screen
    curated -> the curated set (error if there is none)
    """
    if peer_set not in PEER_SETS:
        raise ValueError(f"peer_set must be one of {PEER_SETS}")
    if peer_set == "auto":
        return None
    cur = curated_peers_for(ticker)
    if peer_set == "curated" and cur is None:
        raise ValueError(f"No curated peer set for {ticker} in peers_overrides.yaml")
    return cur


def peer_config_for(n_peers: int, size_band: tuple[float, float] = (0.25, 4.0), region: str = "Global") -> PeerConfig:
    """Widen industry -> group -> sector until at least n_peers pass the filters (D-038)."""
    return PeerConfig(size_band=tuple(size_band), region=region, min_peers=n_peers, top_n=n_peers)


def build_from_tickers(
    ticker: str,
    peer_tickers: list[str] | tuple[str, ...],
    reporting_currency: str = DEFAULT_REPORTING_CURRENCY,
    comps_config: CompsConfig | None = None,
    provider: DataProvider | None = None,
    fx_provider: FxProvider | None = None,
    refresh: bool = False,
) -> CompsRun:
    """Fetch the target and an explicit peer list, convert at ONE FX date and build the comps."""
    provider = provider or YFinanceProvider()
    fx_provider = fx_provider or YFinanceFxProvider()
    peer_tickers = list(dict.fromkeys(t for t in peer_tickers if t != ticker))   # dedupe, keep order
    if not peer_tickers:
        raise ValueError("Select at least one peer")

    failures: dict[str, str] = {}

    def fetch(t: str) -> CompanyData | None:
        try:
            return provider.fetch(t, refresh=refresh)
        except DataFetchError as exc:
            failures[t] = str(exc)
            return None

    target = provider.fetch(ticker, refresh=refresh)
    with ThreadPoolExecutor(max_workers=4) as pool:
        peers = [c for c in pool.map(fetch, peer_tickers) if c is not None]

    # One valuation date for ALL FX rates: the latest price date in the set (D-015).
    fx_date = max([target.data_date] + [p.data_date for p in peers])

    def convert(c: CompanyData) -> CompanyData | None:
        try:
            return convert_company(c, reporting_currency, fx_date, fx_provider)
        except FxError as exc:
            failures[c.ticker] = str(exc)
            return None

    target_ccy = convert_company(target, reporting_currency, fx_date, fx_provider)
    peers_ccy = [p for p in map(convert, peers) if p is not None]
    if not peers_ccy:
        raise DataFetchError(f"{ticker}: no peer could be fetched ({failures})")
    return CompsRun(build_comps(peers_ccy, target_ccy, comps_config), None, failures)


def run_comps(
    ticker: str,
    max_peers: int = 10,
    reporting_currency: str = DEFAULT_REPORTING_CURRENCY,
    peer_config: PeerConfig | None = None,
    comps_config: CompsConfig | None = None,
    include: list[str] | tuple[str, ...] = (),
    exclude: list[str] | tuple[str, ...] = (),
    provider: DataProvider | None = None,
    fx_provider: FxProvider | None = None,
    refresh: bool = False,
    universe: Universe | None = None,
    peer_set: str = "default",
) -> CompsRun:
    provider = provider or YFinanceProvider()
    fx_provider = fx_provider or YFinanceFxProvider()
    peer_config = peer_config or PeerConfig(top_n=max_peers)

    selection = select_peers(ticker, peer_config, include=include, exclude=exclude, universe=universe,
                             provider=provider, fx_provider=fx_provider,
                             curated=resolve_curated(ticker, peer_set))
    peer_tickers = list(selection.top(max_peers).index)
    run = build_from_tickers(ticker, peer_tickers, reporting_currency, comps_config, provider, fx_provider, refresh)
    run.selection = selection
    return run
