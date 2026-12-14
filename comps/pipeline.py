"""End-to-end run: ticker -> peers -> data -> FX -> multiples. Shared by the Excel export, CLI and UI.

Two steps, so a user can edit the peer list in between (Phase 5):
    select_peers(...)                -> ranked candidates (comps.peers.select)
    build_from_tickers(target, list) -> fetched, FX-converted, CompsResult
run_comps() chains both with the automatic top-N list.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from comps.calc.comparability import ComparabilityCheck, assess_comps
from comps.calc.multiples import CompsConfig, CompsResult, build_comps
from comps.data.fetch import DataFetchError, DataProvider, YFinanceProvider
from comps.data.fx import DEFAULT_REPORTING_CURRENCY, FxError, FxProvider, YFinanceFxProvider, convert_company
from comps.data.models import CompanyData
from comps.peers.alternatives import DEFAULT_RULES, PeerSetOption, auto_option, build_alternatives
from comps.peers.embeddings import DescriptionIndex, load_descriptions
from comps.peers.search import NameIndex
from comps.peers.select import PeerConfig, PeerSelection, select_peers
from comps.peers.universe import Universe, load_universe
from comps.reference import CuratedPeers, curated_peers_for

# The alternatives are chosen from the same automatic screen (no second screen), so a key such as
# "industry" or "profile" is valid for any company but is only AVAILABLE when that rule yields a usable,
# genuinely different list (comps.peers.alternatives).
ALTERNATIVE_SETS = tuple(DEFAULT_RULES)
PEER_SETS = ("default", "auto", "curated", *ALTERNATIVE_SETS)
AUTO_SET_LABEL = "Auto-selected"      # what the app and CLI call the automatic list
_NOT_LOADED = object()


@dataclass
class CompsRun:
    result: CompsResult
    selection: PeerSelection | None
    failures: dict[str, str] = field(default_factory=dict)   # ticker -> reason it was dropped
    # Which labelled peer set the peers came from (D-059): the automatic list or an alternative built
    # by a general rule. None = an explicit ticker list, or a list the user edited by hand.
    peer_set: PeerSetOption | None = None
    alternatives: tuple[PeerSetOption, ...] = ()             # the other sets offered for this company

    @property
    def comparability(self) -> ComparabilityCheck:
        """Is this peer set a fair yardstick for the target? One verdict with reasons (D-058).
        The banner names the other peer sets available, never the one already in use."""
        related = dict(self.selection.related) if self.selection is not None else None
        return assess_comps(self.result, alternatives=tuple(label for _, label in self.other_sets),
                            related=related)

    @property
    def other_sets(self) -> tuple[tuple[str, str], ...]:
        """(key, label) of the peer sets the user can switch to: every set but the one used. The
        automatic list is offered whenever a screen sits behind the run (also after a hand edit)."""
        used = self.peer_set.key if self.peer_set else None
        out = [("auto", AUTO_SET_LABEL)] if (self.selection is not None and used != "auto") else []
        return tuple(out + [(o.key, o.label) for o in self.alternatives if o.key != used])

    def export_options(self) -> dict:
        """Keyword arguments for the Excel export, so the workbook states which peer set was used,
        how it was built, the other sets on offer and the same comparability verdict as the screen."""
        # Same sets as other_sets: every set but the one in use, with the automatic list first whenever a
        # screen sits behind the run (also after a hand edit). It is rebuilt with the number of peers the
        # user asked for (the screen's top_n), not the size of the alternative in use.
        used = self.peer_set.key if self.peer_set else None
        others = [o for o in self.alternatives if o.key != used]
        if self.selection is not None and used != "auto":
            others.insert(0, auto_option(self.selection, self.selection.config.top_n))
        return {"peer_set": self.peer_set, "alternatives": tuple(others), "comparability": self.comparability}


@dataclass
class Services:
    """The swappable data layer in one place (D-001): replace these to use a paid provider."""

    provider: DataProvider
    fx_provider: FxProvider
    _universe: Universe | None = None
    _descriptions: DescriptionIndex | None | object = _NOT_LOADED
    _name_index: NameIndex | None = None

    @property
    def universe(self) -> Universe:
        if self._universe is None:
            self._universe = load_universe()
        return self._universe

    @property
    def name_index(self) -> NameIndex:
        """Company-name lookup over the universe, built once (no network call, D-056)."""
        if self._name_index is None:
            self._name_index = NameIndex(self.universe)
        return self._name_index

    @property
    def descriptions(self) -> DescriptionIndex | None:
        """Business-description vectors (downloaded once); None if unavailable (screen still works)."""
        if self._descriptions is _NOT_LOADED:
            self._descriptions = load_descriptions()
        return self._descriptions


def default_services() -> Services:
    return Services(YFinanceProvider(), YFinanceFxProvider())


def resolve_curated(ticker: str, peer_set: str = "default") -> CuratedPeers | None:
    """Which peer set to use (D-045).

    default -> the automatic screen (same as auto). A curated set is never applied silently: per-ticker
               choices must be an explicit, labelled user action (D-051).
    auto    -> the automatic screen
    industry / profile -> the automatic screen; the alternative is picked from it afterwards (choose_peer_set)
    curated -> the curated set from peers_overrides.yaml (error if there is none)
    """
    if peer_set not in PEER_SETS:
        raise ValueError(f"peer_set must be one of {PEER_SETS}")
    if peer_set != "curated":
        return None                      # default, auto and the alternatives all start from the automatic screen
    cur = curated_peers_for(ticker)
    if peer_set == "curated" and cur is None:
        raise ValueError(f"No curated peer set for {ticker} in peers_overrides.yaml")
    return cur


def peer_set_options(selection: PeerSelection, n: int) -> tuple[PeerSetOption, tuple[PeerSetOption, ...]]:
    """The automatic list and the alternatives available for this screen. Instant: it only re-ranks the
    candidates the screen already scored, so callers can compute it once per selection."""
    return auto_option(selection, n), tuple(build_alternatives(selection, n))


def choose_peer_set(selection: PeerSelection, peer_set: str, n: int,
                    alternatives: tuple[PeerSetOption, ...] | None = None
                    ) -> tuple[PeerSetOption, tuple[PeerSetOption, ...]]:
    """(the option to use, all alternatives). default/auto/curated -> the automatic list (a curated
    screen already made it the curated list). An alternative key must be one that is available for
    this company, else a ValueError names the available ones."""
    auto, alts = peer_set_options(selection, n) if alternatives is None else (auto_option(selection, n), alternatives)
    if peer_set not in ALTERNATIVE_SETS:
        return auto, alts
    for opt in alts:
        if opt.key == peer_set:
            return opt, alts
    available = ", ".join([f"auto ({AUTO_SET_LABEL})"] + [f"{o.key} ({o.label})" for o in alts])
    raise ValueError(f"Peer set '{peer_set}' is not available for {selection.target.ticker}; "
                     f"available: {available}")


def same_peers(option: PeerSetOption | None, tickers: list[str] | tuple[str, ...]) -> PeerSetOption | None:
    """The option if the list built is exactly its tickers, else None (the user edited the list by hand)."""
    return option if option is not None and set(option.tickers) == set(tickers) else None


def peer_config_for(n_peers: int, size_band: tuple[float, float] | None = None, region: str = "Global") -> PeerConfig:
    """Peer screen settings for a list of n_peers (default size band: the relaxed 0.1x-10x, D-051)."""
    size_band = size_band or PeerConfig().size_band
    return PeerConfig(size_band=tuple(size_band), region=region, min_peers=n_peers, top_n=n_peers)


def build_from_tickers(
    ticker: str,
    peer_tickers: list[str] | tuple[str, ...],
    reporting_currency: str = DEFAULT_REPORTING_CURRENCY,
    comps_config: CompsConfig | None = None,
    provider: DataProvider | None = None,
    fx_provider: FxProvider | None = None,
    refresh: bool = False,
    peer_set: PeerSetOption | None = None,
    alternatives: tuple[PeerSetOption, ...] = (),
    progress: Callable[[str], None] | None = None,
) -> CompsRun:
    """Fetch the target and an explicit peer list, convert at ONE FX date and build the comps.
    peer_set / alternatives are only recorded on the run (None = a list nobody labelled or edited).
    `progress` (optional) receives a short status line as companies are fetched, for a loading indicator."""
    say = progress or (lambda _text: None)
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

    total = len(peer_tickers) + 1
    say(f"Fetching financials 0/{total}…")
    target = provider.fetch(ticker, refresh=refresh)
    say(f"Fetching financials 1/{total}…")
    peers = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        # Results are read here, in the calling thread, so the status line can be updated from it.
        for i, c in enumerate(pool.map(fetch, peer_tickers), 2):
            say(f"Fetching financials {i}/{total}…")
            if c is not None:
                peers.append(c)
    say("Converting currencies and computing multiples…")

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
    return CompsRun(build_comps(peers_ccy, target_ccy, comps_config), None, failures, peer_set, tuple(alternatives))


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
    descriptions: DescriptionIndex | None | str = "auto",
) -> CompsRun:
    """Select peers and build the comps. descriptions="auto" loads them unless a test universe is passed."""
    provider = provider or YFinanceProvider()
    fx_provider = fx_provider or YFinanceFxProvider()
    peer_config = peer_config or PeerConfig(top_n=max_peers)

    if isinstance(descriptions, str):
        descriptions = load_descriptions() if universe is None else None
    selection = select_peers(ticker, peer_config, include=include, exclude=exclude, universe=universe,
                             provider=provider, fx_provider=fx_provider,
                             curated=resolve_curated(ticker, peer_set), descriptions=descriptions)
    # An alternative that is not available for this company stops here, before any financials are fetched.
    option, alternatives = choose_peer_set(selection, peer_set, max_peers)
    run = build_from_tickers(ticker, list(option.tickers), reporting_currency, comps_config, provider,
                             fx_provider, refresh, peer_set=option, alternatives=alternatives)
    run.selection = selection
    return run
