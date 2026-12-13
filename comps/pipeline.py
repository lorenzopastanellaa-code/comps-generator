"""End-to-end run: ticker -> peers -> data -> FX -> multiples. Shared by the Excel export, CLI and UI."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from comps.calc.multiples import CompsConfig, CompsResult, build_comps
from comps.data.fetch import DataFetchError, DataProvider, YFinanceProvider
from comps.data.fx import DEFAULT_REPORTING_CURRENCY, FxError, FxProvider, YFinanceFxProvider, convert_company
from comps.data.models import CompanyData
from comps.peers.select import PeerConfig, PeerSelection, select_peers
from comps.peers.universe import Universe


@dataclass
class CompsRun:
    result: CompsResult
    selection: PeerSelection | None
    failures: dict[str, str] = field(default_factory=dict)   # ticker -> reason it was dropped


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
) -> CompsRun:
    provider = provider or YFinanceProvider()
    fx_provider = fx_provider or YFinanceFxProvider()
    peer_config = peer_config or PeerConfig(top_n=max_peers)

    selection = select_peers(ticker, peer_config, include=include, exclude=exclude, universe=universe,
                             provider=provider, fx_provider=fx_provider)
    peer_tickers = list(selection.top(max_peers).index)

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
    result = build_comps(peers_ccy, target_ccy, comps_config)
    return CompsRun(result, selection, failures)
