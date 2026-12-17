"""Streamlit UI: search a company -> screen peers -> build comps -> peer-implied value -> Excel.

Launch from the project folder:   streamlit run app.py

Shareable links reproduce a view, e.g.  ?ticker=RACE.MI&peers=8&region=Europe&ccy=EUR&build=1

Page (top to bottom, the same on a phone and on a desktop):
  * Search box with live suggestions, "Find peers", one-click example companies.
  * Step strip: Screen -> Build -> Value (each step scrolls to its section once it exists).
  * 1 Screen: ranked candidates with a 'Use' tick box; untick to remove, add companies by name or ticker.
  * 2 Build:  headline figures, interactive charts (click a peer to leave it out), the multiples table.
  * 3 Value:  the peer-implied target price with its range and weights, the football field, the Excel file.
Filters (region, size band, number of peers), valuation settings and the daily workbooks are in the sidebar.

Nothing here computes a finance number: the page only calls comps.pipeline, comps.calc and comps.ui.view.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from comps import freshness

# The hosted app is updated by pulling new files into a server that keeps running: this script is
# read again from disk, but modules imported earlier stay in memory in their old version (D-064).
# So on every run: if the project's files changed, forget its modules and the shared caches built
# from them; and if this browser session was started on older code, start it afresh (its stored
# objects belong to the old classes). Links keep working: the query string rebuilds the view.
ROOT = Path(__file__).resolve().parent
ss = st.session_state
_stamp = freshness.code_stamp(ROOT)
if freshness.code_changed(ROOT):
    freshness.drop_project_modules()
    st.cache_resource.clear()
if ss.get("_code_stamp", _stamp) != _stamp:
    ss.clear()
ss["_code_stamp"] = _stamp

try:
    import comps.pipeline as pipeline
    import comps.refresh as refresh
    from comps import recorded
    from comps.calc.comparability import is_financial
    from comps.calc.multiples import SPECS_BY_KEY, CompsConfig
    from comps.calc.target_price import candidates as price_candidates
    from comps.calc.target_price import equal_weights, is_equal_weights, rebalance_weights, target_price
    from comps.output.excel import default_filename, workbook_bytes
    from comps.peers.embeddings import load_descriptions
    from comps.peers.search import NameIndex, Resolution
    from comps.peers.select import ProviderUnavailable, score_method_text, select_peers
    from comps.peers.universe import REGION_CHOICES
    from comps.reference import case_studies, curated_peers_for
    from comps.ui import desk, theme
    from comps.ui.view import (
        CUSTOM_SET_LABEL,
        DEFAULT_TICKER,
        EXAMPLES,
        SCORE_COLUMNS,
        STAT_INDEX,
        banner_markdown,
        candidates_frame,
        cell_notes,
        chosen_from_editor,
        cross_check_text,
        ev_bridge_frame,
        flags_list,
        fmt_m,
        fmt_premium,
        fmt_x,
        hidden_note,
        implied_css,
        implied_frame,
        link_query,
        multiples_css,
        multiples_frame,
        parse_link,
        premium_to_median,
        screen_fit_text,
        set_choices,
        set_label,
        table_footnotes,
        target_line,
        target_price_frame,
    )
except ImportError:
    # Old modules were still in memory (a deploy that this process had no stamp for yet): reload
    # them once and run again. A second failure in a row is a real import error and is shown.
    if ss.get("_reloaded"):
        raise
    freshness.drop_project_modules()
    st.cache_resource.clear()
    ss.clear()
    ss["_reloaded"] = True
    st.rerun()
ss.pop("_reloaded", None)

CURRENCIES = ["USD", "EUR", "GBP", "CHF", "JPY", "CNY", "HKD", "CAD", "AUD", "SEK", "NOK", "DKK", "INR", "KRW", "BRL"]
SUBTITLE = "Screen comparable companies worldwide, build trading multiples and read the peer-implied value."
SEARCH_PLACEHOLDER = "Company or ticker"
DISCLAIMER = ("Global Trading Comps · Full screens use Yahoo Finance via yfinance (unofficial, can be incomplete or delayed), "
              "cached for 24 hours · Educational, not investment advice.")
# Size band choices, as multiples of the target's market cap. Fixed labels with a "." decimal, so the
# control reads the same in every browser language.
BAND_LOW = (0.05, 0.1, 0.2, 0.25, 0.33, 0.5)
BAND_HIGH = (2.0, 3.0, 5.0, 10.0, 20.0)

st.set_page_config(**theme.page_config(), layout="wide", initial_sidebar_state="collapsed")    # page title and the brand icon come from the theme
theme.inject_theme()                                        # once per run: tokens, components, motion
ss = st.session_state


@st.cache_resource(show_spinner="Loading the global equity universe…")
def shared_universe():
    """One copy of the ~42k-company universe for every visitor (parquet cache, 30-day refresh)."""
    return pipeline.load_universe()


@st.cache_resource(show_spinner="Loading business-description vectors…")
def shared_descriptions():
    """Description vectors for the business-model similarity (D-051); None if they can't be loaded."""
    return load_descriptions()


@st.cache_resource(show_spinner="Indexing company names…")
def shared_name_index() -> NameIndex:
    """Name and ticker lookup, built once from the shared universe (no network call, D-056)."""
    return NameIndex(shared_universe())


def services() -> pipeline.Services:
    """One data layer per browser session (yfinance by default; swappable, D-001)."""
    if "services" not in ss:
        svc = pipeline.default_services()
        if svc._universe is None:
            svc._universe = shared_universe()
            svc._name_index = shared_name_index()
        ss.services = svc
    return ss.services


def suggestions() -> dict[str, str]:
    """Search-box options: "Company (TICKER)" -> ticker for the largest companies, built once per session."""
    if "suggestions" not in ss:
        ss.suggestions = services().name_index.suggestions()
    return ss.suggestions


def notice(level: str, title: str, body: str = "") -> None:
    """Status banner (poor = red, caution = amber, ok = green). The theme helper escapes both texts."""
    st.html(theme.banner(level, title, body))


def show_error(prefix: str, exc: Exception) -> None:
    msg = str(exc)
    if ": " in msg and prefix.endswith(" " + msg.split(": ", 1)[0]):
        msg = msg.split(": ", 1)[1]
    rate_limited = any(k in msg.lower() for k in ("too many requests", "rate limit", "ratelimit", "429"))
    if rate_limited and "try again" not in msg.lower():
        msg += " (Yahoo Finance is rate-limiting this server: wait a minute and try again.)"
    st.error(f"{prefix} — {msg}")


def progress_in(slot):
    """A progress callback that shows each status line in a skeleton placed in `slot`."""
    return lambda message: slot.html(theme.skeleton(message))


def run_selection(ticker: str, params: dict, include: list[str], chosen: list[str] | None,
                  peer_set: str = "default") -> None:
    """Screen peers. peer_set: default/auto = the automatic screen | curated = the hand-picked set, if any |
    industry/profile = an alternative set, picked from the automatic screen once it has run.

    The alternatives are worked out here, ONCE per screen, and kept in the session: switching between them
    afterwards only changes which peers are ticked (see switch_peer_set), it never screens again.
    A set that does not exist for this company falls back to the automatic one, with a visible note.
    """
    svc = services()
    if svc._descriptions is pipeline._NOT_LOADED:
        svc._descriptions = shared_descriptions()
    n = params["n_peers"]
    cfg = pipeline.peer_config_for(n, params["band"], params["region"])
    wanted = "auto" if peer_set == "default" else peer_set
    note = None
    if wanted == "curated" and not curated_peers_for(ticker):
        note = f"There is no hand-picked peer set for {ticker}: showing the automatic set."
        wanted = "auto"
    curated = pipeline.resolve_curated(ticker, "curated") if wanted == "curated" else None
    say = progress_in(status_slot)
    recording = None
    say(f"Screening peers for {ticker}…")
    try:
        # A refused hosted session should not fan out into more Yahoo calls.
        if ss.get("pause_until", 0) > time.monotonic():
            raise ProviderUnavailable(ss.pause_reason)
        sel = select_peers(ticker, cfg, include=include, universe=svc.universe, provider=svc.provider,
                           fx_provider=svc.fx_provider, curated=curated, descriptions=svc.descriptions,
                           progress=say)
    except ProviderUnavailable as exc:
        if ss.get("pause_until", 0) <= time.monotonic() and re.search(r"HTTP (401|403|429)\b", str(exc)):
            ss.pause_until = time.monotonic() + 120
            ss.pause_reason = "Live screening paused for two minutes after a Yahoo Finance refusal."
        recording = recorded.load(ticker, refresh.SNAPSHOTS_DIR)
        if recording is None or include:
            raise
        sel = recording.selection
        note = ("The curated screen needs live data. Showing the recorded automatic screen."
                if wanted == "curated" else None)
        if wanted == "curated":
            wanted = "auto"
        ss.recorded_reason = str(exc)
    finally:
        status_slot.empty()
    alternatives = pipeline.peer_set_options(sel, n)[1]
    available = {o.key: o for o in alternatives}
    if wanted in available:
        option = available[wanted]
    else:
        option = pipeline.choose_peer_set(sel, "auto", n, alternatives)[0]
        if wanted not in ("auto", "curated"):                # an unknown key, or one not available here
            note = (f"The peer set '{wanted}' is not available for {ticker}: showing the automatic set "
                    f"(available: {', '.join(['auto', *available])}).")
            wanted = "auto"
    ss.recording = recording
    ss.selection, ss.ticker, ss.params, ss.include = sel, ticker, params, include
    ss.peer_set = wanted
    ss.alternatives, ss.set_option, ss.set_note = alternatives, option, note
    ss.base_chosen = chosen if chosen is not None else (list(option.tickers) if option.key != "auto" else None)
    ss.editor_version = ss.get("editor_version", 0) + 1    # fresh editor for the new candidate list
    ss.left_out = []
    ss.pop("run", None)
    _update_link(build=False)


def switch_peer_set(key: str) -> None:
    """Change the peer set. Between the automatic set and the alternatives nothing is screened again: the
    candidates are already scored, only the ticked peers and the table order change. The curated set
    comes from a different screen, so going to or from it screens again. If comps were already built,
    they are rebuilt for the new set straight away, so the charts move to the new peers."""
    rebuild = "run" in ss
    if (key == "curated") != (ss.selection.curated is not None):
        run_selection(ss.ticker, ss.params, include=ss.include, chosen=None, peer_set=key)
    else:
        option, _ = pipeline.choose_peer_set(ss.selection, key, ss.params["n_peers"], ss.alternatives)
        ss.peer_set, ss.set_option, ss.set_note = key, option, None
        ss.base_chosen = list(option.tickers)
        ss.editor_version += 1
        ss.left_out = []
        ss.pop("run", None)
        _update_link(build=False)
    ss.auto_build = rebuild


def run_build(chosen: list[str]) -> None:
    # The run keeps its label only while the list is exactly the set's own peers; any hand edit makes it a
    # custom list (peer_set None), so the banner and the workbook never credit a rule with a list it did not make.
    used = pipeline.same_peers(ss.set_option, chosen)
    say = progress_in(status_slot)
    config = CompsConfig(include_leases=ss.include_leases)
    if ss.recording:
        result = ss.recording.build(chosen, config)
        run = pipeline.CompsRun(result, ss.selection, peer_set=used, alternatives=ss.alternatives)
    else:
        say(f"Fetching financials for {ss.ticker} and {len(chosen)} peers…")
        try:
            run = pipeline.build_from_tickers(ss.ticker, chosen, ss.currency, config,
                                              services().provider, services().fx_provider,
                                              peer_set=used, alternatives=ss.alternatives, progress=say)
        finally:
            status_slot.empty()
    run.selection = ss.selection
    ss.run, ss.run_peers = run, list(chosen)
    ss.run_check = run.comparability                       # worked out once, not on every rerun
    ss.run_set_label = set_label(used, ss.selection) if used else CUSTOM_SET_LABEL
    ss.run_settings = (run.result.currency, ss.include_leases)
    ss.run_id = ss.get("run_id", 0) + 1
    ss.pop("xlsx", None)
    _update_link(build=True)


def _update_link(build: bool) -> None:
    p = ss.params
    st.query_params.from_dict(link_query(ss.ticker, p["n_peers"], p["band"], p["region"],
                                         ss.get("currency", "USD"), ss.get("include_leases", True), build,
                                         ss.get("peer_set", "default")
                                         if ss.get("alternatives") or curated_peers_for(ss.ticker) else "default"))


def render_daily_comps() -> None:
    """Workbooks rebuilt every weekday by GitHub Actions (snapshots/latest/, see comps/refresh.py)."""
    st.header("Daily comps")
    manifest = refresh.load_latest(refresh.SNAPSHOTS_DIR)
    if not manifest:
        st.caption("No automated refresh has run yet.")
        return
    when = pd.Timestamp(manifest["refreshed_at"]).strftime("%d %b %Y, %H:%M UTC")
    st.caption(f"Latest refresh: **{when}** · {manifest['peers']} peers · {manifest['currency']} · "
               "rebuilt every weekday after the European close.")
    failed = []
    for ticker, info in manifest["tickers"].items():
        if not snapshot(ticker, info, sidebar=True):
            failed.append(ticker)
    if failed:
        st.caption("Not available today: " + ", ".join(failed))


def snapshot(ticker, info=None, sidebar=False):
    if info is None:
        manifest = refresh.load_latest(refresh.SNAPSHOTS_DIR) or {}
        info = manifest.get("tickers", {}).get(ticker, {})
    path = info.get("path")
    if not path:
        return False
    try:
        data = path.read_bytes()
    except OSError:
        return False
    day = desk.snapshot_date(ticker, data)
    if not day:
        return False
    stale = not sidebar or info.get("status") != "ok" or day < pd.Timestamp.now(tz="UTC").date()
    state = "Stale snapshot" if stale else "Snapshot"
    st.html(f'<div class="source-date">{state} · Yahoo Finance · {day:%d %b %Y}</div>')
    st.download_button(ticker if sidebar else f"Download {ticker} snapshot (.xlsx)", data,
                       file_name=f"{ticker}_snapshot_{day}.xlsx", key=f"archive_{sidebar}_{ticker}",
                       width="stretch", on_click="ignore")
    return True


def unavailable(ticker, exc, prefix):
    show_error(prefix, exc)
    if not snapshot(ticker):
        st.caption(f"No verified snapshot available for {ticker}.")
        if isinstance(exc, ProviderUnavailable):
            ss.estimate_symbol = ticker
            available = (refresh.load_latest(refresh.SNAPSHOTS_DIR) or {}).get("tickers", {})
            names = [name for name in available if recorded.load(name, refresh.SNAPSHOTS_DIR)]
            if names:
                st.caption("Search these companies to build from recorded data · " + " · ".join(names))


@st.fragment
def demo():
    with st.container(key="ferrari"):
        info, plot = st.columns([2, 3], gap="large")
        with info:
            st.html('<div class="marque">Ferrari <small>RACE.MI</small></div>')
            day = desk.ferrari("auto")[0].target.company.data_date
            st.html(f'<div class="source-date">Recorded demo <span>Yahoo Finance</span> {day:%d %b %Y}</div>')
            choice = st.segmented_control("Ferrari peers", ["Auto-selected", "Curated luxury"],
                                          default="Auto-selected", label_visibility="collapsed",
                                          required=True, key="demo_set")
            mode = "auto" if choice == "Auto-selected" else "curated"
            result, option, tp = desk.ferrari(mode)
            other = "curated" if mode == "auto" else "auto"
            delta = tp.mid - desk.ferrari(other)[2].mid
            comparison = "vs luxury" if mode == "auto" else "vs auto"
            st.html(f'<div class="quote {mode}" aria-live="polite" aria-atomic="true">Peer-implied price'
                    f'<div class="price-line"><strong>€{tp.mid:.2f}</strong>'
                    f'<span class="change">{"+" if delta > 0 else "−"}€{abs(delta):.2f} {comparison}</span></div>'
                    f'<dl class="ledger"><div><dt>Blended range</dt><dd>€{tp.low:.2f} – €{tp.high:.2f}</dd></div>'
                    f'<div><dt>Market price</dt><dd>€{tp.current:.2f}</dd></div>'
                    f'<div><dt>Gap to market</dt><dd>{tp.upside:+.1%}</dd></div></dl></div>')
            st.html('<div class="peer-story">' + (
                "GM and Toyota anchor the auto screen. Try luxury peers to test Ferrari’s pricing power."
                if mode == "auto" else
                "Hermès, LVMH and Porsche lift the blend. Ferrari still trades above the luxury range."
            ) + '</div>')
            st.download_button("Download demo Excel", desk.demo_book(mode), f"Ferrari_{mode}_{day}.xlsx",
                               type="primary", width="stretch", on_click="ignore", icon=":material/download:")
        with plot:
            st.html('<div class="range-title">Valuation by multiple<span>EUR per share</span></div>')
            st.plotly_chart(desk.field(mode), key="demo_chart", config=desk.charts.PLOTLY_CONFIG, theme=None)
            st.html(desk.comparison(mode))
            st.html('<div class="source-date">Bars show the middle 50%. Ticks mark medians. Each multiple has equal weight.</div>')
        with st.expander(f"Which of the {len(result.peers)} peers count?"):
            st.write(option.how)
            frame = multiples_frame(result)
            st.html(theme.bank_table_html(frame, css=multiples_css(result, frame),
                                          stats_rows=STAT_INDEX, notes=cell_notes(result)))
            for line in table_footnotes(result)[1]:
                st.caption(line)


def match_buttons(matches, prefix: str, limit: int = 6) -> str | None:
    """One button per suggestion ("Company — TICKER · Exchange · Country · size"); returns the ticker clicked."""
    clicked = None
    for i, m in enumerate(matches[:limit]):
        if st.button(m.label, key=f"{prefix}_{i}_{m.symbol}", width="stretch"):
            clicked = m.symbol
    return clicked


def render_lookup(prefix: str) -> str | None:
    """Show what the last search resolved to, or the companies to choose from (never a silent guess)."""
    res: Resolution | None = ss.get("lookup")
    if res is None:
        return None
    if res.status == "none":
        st.error(res.reason)
        return None
    if res.status == "ambiguous":
        notice("caution", f"{res.reason} Choose a company:")
        return match_buttons(res.matches, f"{prefix}_pick")
    if res.match is None:
        return None
    typed_ticker = res.reason == "ticker"
    if typed_ticker and res.query.strip().upper() == res.match.symbol and res.match.primary:
        return None                                          # a plain primary ticker needs no explanation
    st.caption(f"'{res.query}' → **{res.match.label}**")
    others = () if typed_ticker else res.alternatives
    if others:
        with st.expander(f"Other matches ({min(len(others), 5)})"):
            return match_buttons(others, f"{prefix}_alt", limit=5)
    return None


def resolve_peers(text: str, target: str) -> tuple[list[str], list[str]]:
    """Company names or tickers typed in "Add peers" -> (tickers, messages for what could not be used).

    The same lookup as the main search (comps/peers/search.py): a name that could mean several companies
    is never guessed, the user is told which tickers it could be. Entries are separated by commas,
    semicolons or new lines; a group of plain tickers separated by spaces also works ("RMS.PA MC.PA").
    """
    index = services().name_index
    tickers, problems = [], []
    for part in (p.strip() for p in re.split(r"[,;\n]+", text or "")):
        if not part:
            continue
        res = index.resolve(part)
        if res.status != "resolved" and " " in part:        # several tickers separated by spaces
            pieces = [index.resolve(w) for w in part.split()]
            if all(r.status == "resolved" and r.reason == "ticker" for r in pieces):
                tickers += [r.ticker for r in pieces]
                continue
        if res.status == "resolved":
            tickers.append(res.ticker)
        elif res.status == "ambiguous":
            options = ", ".join(f"{m.symbol} ({m.name})" for m in res.matches[:5])
            problems.append(f"'{part}' could mean several companies. Use the ticker of the one you mean: {options}.")
        else:
            problems.append(f"'{part}': {res.reason}")
    return [t for t in dict.fromkeys(tickers) if t != target], problems


# ============================================================================================ callbacks
# A search, a chip or a button only records WHAT the user asked for; the page then acts on it once,
# further down, with the filters currently set in the sidebar.

def _ask(query: str | None) -> None:
    if query and str(query).strip():
        ss.pending_query = str(query).strip()


def _on_search(key: str) -> None:
    _ask(ss.get(key))


def _on_example(key: str) -> None:
    label = ss.get(key)
    if label:
        ss.pending_query = dict(EXAMPLES).get(label, label)
        ss.pending_set = "auto"
        ss[key] = None                                     # the chip is a button, not a lasting choice


def _rebalance(changed: str, keys: dict[str, str]) -> None:
    """One weight was edited: rescale the other inputs so that the weights add up to 100% again."""
    new = rebalance_weights({k: ss[widget] for k, widget in keys.items()}, changed)
    for k, widget in keys.items():
        ss[widget] = round(new[k], 1)


def _bring_back(key: str) -> None:
    """A peer left out by a click on the chart is ticked again and the comps are rebuilt."""
    ticker = ss.get(key)
    if ticker and "run" in ss:
        ss.left_out = [t for t in ss.get("left_out", []) if t != ticker]
        ss.base_chosen = list(dict.fromkeys([*ss.run_peers, ticker]))
        ss.editor_version += 1
        ss.chart_version = ss.get("chart_version", 0) + 1  # a fresh chart: no old click left in it
        ss.click_seen = None
        ss.auto_build = True
        ss[key] = None


link = parse_link(st.query_params.to_dict(), REGION_CHOICES, CURRENCIES)
# A link is acted on only when the session opens; later the app itself keeps the URL in sync.
open_from_link = bool(link["ticker"]) and "session_started" not in ss
ss.session_started = True
ss.setdefault("search_version", 0)
ss.setdefault("chart_version", 0)
ss.setdefault("left_out", [])

# ============================================================================================ page frame
# Placeholders in page order; they are filled further down, once we know what to show.
with st.container(horizontal=True, vertical_alignment="center", key="masthead"):
    st.html(theme.header("Global Trading Comps"))
    with st.container(horizontal=True, vertical_alignment="center", width="content", key="venues"):
        st.html('<span class="venue-label">Exchange closes</span>', width="content")
        for label, symbol in (("TSMC", "2330.TW"), ("MORNSUN", "1240.TWO")):
            st.button(label, key="venue_" + symbol, type="tertiary", on_click=_ask, args=(symbol,),
                      help=f"Open {symbol} closing price and exchange multiples")
search_area = st.container(key="searchbox")
lookup_area = st.container()
steps_area = st.container(key="stepbar")
steps_slot = steps_area.empty()
status_slot = st.empty()                                    # skeleton + one-line status while data loads

# ============================================================================================ sidebar
with st.sidebar:
    st.header("Filters")
    region = st.selectbox("Peer region", REGION_CHOICES, index=REGION_CHOICES.index(link["region"]))
    lows = sorted({*BAND_LOW, link["band"][0]})
    highs = sorted({*BAND_HIGH, link["band"][1]})
    c1, c2 = st.columns(2)
    band_lo = c1.selectbox("Smallest peer", lows, index=lows.index(link["band"][0]), format_func=lambda v: f"{v:g}x",
                           help="Smallest peer as a multiple of the target's market cap (0.1x = a tenth of its size).")
    band_hi = c2.selectbox("Largest peer", highs, index=highs.index(link["band"][1]), format_func=lambda v: f"{v:g}x",
                           help="Largest peer as a multiple of the target's market cap.")
    n_peers = st.slider("Number of peers", min_value=3, max_value=25, value=link["n_peers"])
    # The sidebar is drawn before this run's request is handled, so a company asked for in this very run
    # (search, chip, link) counts as "there is something to screen again".
    nothing_to_screen = "selection" not in ss and not ss.get("pending_query") and not open_from_link
    apply_filters = st.button("Apply filters", width="stretch", disabled=nothing_to_screen,
                              help="Screen the current company again with these filters.")
    st.caption("Filters apply the next time peers are screened.")
    st.header("Valuation settings")
    currency = st.selectbox("Reporting currency", CURRENCIES, index=CURRENCIES.index(link["currency"]),
                            help="Every figure is converted to this currency at one FX date.")
    include_leases = st.checkbox("Count lease liabilities as debt", value=link["leases"],
                                 help="Default (D-025). Untick to compare US GAAP and IFRS lessees on a "
                                      "pre-lease basis.")
    st.caption("Valuation settings apply when you press Build comps; no need to re-screen peers.")
    render_daily_comps()
    with st.expander("About this tool"):
        st.markdown(
            "Global company search. Valuation coverage depends on the listing and data source.\n\n"
            "- **EV** = market cap + total debt (incl. leases) + preferred + minority interest − cash\n"
            "- **LTM** = last four reported quarters; **NTM** = time-weighted blend of current and next "
            "fiscal-year consensus\n"
            "- One reporting currency, one FX date for every figure\n"
            "- Negative or missing denominators → **NM**; values left out of the statistics are shown in "
            "amber with the reason\n"
            "- **Peer-implied price** = the price the target would have on its peers' multiples; not a "
            "forecast or a recommendation\n\n"
            "Full screens use Yahoo Finance via `yfinance` (unofficial, can be incomplete or delayed), cached 24h. "
            "Size band = peer market cap ÷ target market cap in USD.\n\n"
            "TWSE and TPEx supply closing prices and exchange ratios for Taiwan. "
            "Optional model estimates from Fair Value Calculator are separate from market data.\n\n"
            "*Educational use only.*"
        )

# Valuation settings apply at build time, so they can change without re-screening.
ss.currency, ss.include_leases = currency, include_leases
form_params = {"n_peers": n_peers, "band": (float(band_lo), float(band_hi)), "region": region}


def screen_request(ticker: str, peer_set: str) -> bool:
    """Use exchange data for Taiwan listings and the full screen elsewhere."""
    if re.fullmatch(r"[0-9]{4}\.TW(?:O)?", ticker):
        ss.close_symbol = ticker
        st.query_params.from_dict({"ticker": ticker})
        return True
    try:
        run_selection(ticker, form_params, include=[], chosen=None, peer_set=peer_set)
    except Exception as exc:
        ss.pop("selection", None)
        ss.pop("run", None)
        unavailable(ticker, exc, f"Could not screen peers for {ticker}")
        return False
    return True


# ============================================================================================ what was asked
query = ss.pop("pending_query", None)
asked_set = ss.pop("pending_set", "default")
if query:
    ss.pop("close_symbol", None)
    ss.pop("estimate_symbol", None)
    ss.pop("selection", None)
    ss.pop("run", None)
    ss.pop("lookup", None)
    try:
        symbol = query.strip().upper()
        known = symbol if re.fullmatch(r"[0-9]{4}\.TW(?:O)?", symbol) else suggestions().get(query)
    except Exception as exc:
        unavailable(query.upper(), exc, "Company directory unavailable")
        known = None
        query = None
    if known:
        ss.pop("lookup", None)
        screen_request(known, asked_set)
    elif query:
        ss.lookup = services().name_index.resolve(query)    # a name or ticker typed freely (D-056)
        if ss.lookup.status == "resolved":
            screen_request(ss.lookup.ticker, asked_set)
elif apply_filters and "selection" in ss:
    screen_request(ss.ticker, ss.get("peer_set", "default"))
elif open_from_link and re.fullmatch(r"[0-9]{4}\.TW(?:O)?", link["ticker"]):
    screen_request(link["ticker"], "default")
elif open_from_link:
    # Opened from a shareable link: run the same steps a user would click through.
    try:
        run_selection(link["ticker"], {"n_peers": link["n_peers"], "band": link["band"], "region": link["region"]},
                      include=[], chosen=None, peer_set=link["set"])
        if link["build"]:
            run_build(list(ss.set_option.tickers))
    except Exception as exc:
        unavailable(link["ticker"], exc, f"Could not load {link['ticker']}")

# ============================================================================================ search
with search_area:
    try:
        options = suggestions()
    except Exception:
        options = {}
        st.warning("The company directory is unavailable. You can still use the recorded Ferrari demo.")
    search_key = f"search_{ss.search_version}"
    c_box, c_go = st.columns([5, 1], vertical_alignment="bottom")
    c_box.selectbox(
        "Company", list(options), index=None, key=search_key, placeholder=SEARCH_PLACEHOLDER,
        accept_new_options=True, label_visibility="collapsed", on_change=_on_search, args=(search_key,),
        help="Start typing: the largest companies are suggested as you type. For any other listed company, "
             "type its name or its Yahoo ticker (AAPL, RACE.MI, NESN.SW, 7203.T) and press Enter. Names are "
             "matched ignoring case, accents and legal suffixes.")
    if c_go.button("Find peers", type="primary", width="stretch"):
        if ss.get(search_key):
            _ask(ss[search_key])
            st.rerun()
        elif "selection" in ss:
            ss.pending_query = ss.ticker                    # nothing typed: screen the current company again
            st.rerun()
        else:
            st.error("Type a company name or a ticker first.")

with lookup_area:
    picked = render_lookup("main")
    if picked:
        ss.pop("lookup", None)                              # the user has chosen: nothing left to ask
        ss.pending_query = picked
        st.rerun()

# ============================================================================================ landing
if ss.get("estimate_symbol") and "selection" not in ss:
    from comps.ui.model_estimates import render as render_estimates
    render_estimates(ss.estimate_symbol, services().universe.companies)
    # Keep the failed search distinct from the unrelated Ferrari demo.
    st.stop()

if ss.get("close_symbol"):
    from comps.ui.market_close import render
    render(ss.close_symbol)
    st.stop()

if "selection" not in ss:
    demo()
    st.pills("Examples", [label for label, _ in EXAMPLES], key="examples", on_change=_on_example,
             args=("examples",), label_visibility="collapsed",
             help="Runs the automatic peer screen for that company in one click.")
    preview = refresh.load_summary(DEFAULT_TICKER)
    if preview:
        with st.expander("Unilever snapshot · Yahoo Finance"):
            st.html(theme.preview_card(preview))
    for cs in case_studies():
        # One worked example per curated set (peers_overrides.yaml): opens the company on the automatic
        # screen, with the hand-picked set one click away.
        if st.button(f"Case study: {cs.case_study}", key=f"case_{cs.ticker}", type="tertiary",
                     help=f"Opens {cs.ticker} on the automatic screen, with the '{cs.label}' set one click away."):
            ss.pending_query, ss.pending_set = cs.ticker, "auto"
            st.rerun()
    with st.expander("How the method works"):
        st.markdown(
            "1. **Screen.** Candidates are found by business description (what the company says it does), "
            "by industry, and through the neighbours of the closest matches, within the size band and "
            "region. They are ranked by a transparent 0–100 score: business similarity, classification, "
            "EBITDA margin, growth and size. Listed subsidiaries, parents and holding companies of the "
            "target are left out, with the reason shown.\n"
            "2. **Build.** Financials are fetched and converted to one currency at one date. "
            "EV = market cap + debt + preferred + minority interest − cash. Multiples: EV/Revenue, "
            "EV/EBITDA, EV/EBIT and P/E, on a last-twelve-month and a next-twelve-month basis. A value that "
            "is not comparable is shown but left out of the statistics, with the reason.\n"
            "3. **Value.** The peers' 25th percentile, median and 75th percentile multiples give a "
            "peer-implied price range for the target; a weighted blend across multiples is the headline. "
            "It is what the peers' multiples imply, not a forecast. The Excel file has the same numbers as "
            "live formulas."
        )
    st.html(theme.footer(DISCLAIMER))
    st.stop()

sel = ss.selection
params = ss.params

# ============================================================================================ step 1: screen
st.subheader(f"1 · Peers for {sel.target.name}", anchor="screen")
if ss.recording:
    company = ss.recording.target
    notice("caution", f"Stale snapshot · Yahoo Finance · {ss.ticker} price on {company.data_date:%d %b %Y}",
           f"Live screening is unavailable. Edit the {len(sel.candidates)} recorded peers and build comps "
           f"in {company.fx.reporting_currency}. The original screen and FX rates are fixed. "
           "Region, size, currency and manual additions require live data.")
    with st.expander("Data source and original workbook"):
        st.caption(ss.recorded_reason)
        snapshot(ss.ticker)
st.caption(target_line(sel))
for w in sel.warnings:
    # What the screen left out on purpose is information, not a problem; anything else is a caution.
    if w.startswith(("Left out because they are not independent", "Removed duplicate listings")):
        st.caption(f":material/info: {w}")
    else:
        notice("caution", w)
if sel.target.screening.flags:
    notice("caution", "Target data flags: " + "; ".join(sel.target.screening.flags))

if ss.get("set_note"):
    st.info(ss.set_note)
curated_set = None if ss.recording else curated_peers_for(ss.ticker)
fit_slot = None
if ss.alternatives or curated_set:
    # Show the peer-selection judgment, not just the automatic result (D-045): the other sets are one click away.
    choices = set_choices(ss.alternatives, f"{curated_set.label} (curated)" if curated_set else None)
    current = next(label for label, key in choices.items() if key == ss.peer_set)
    picked_set = st.segmented_control(
        "Peer set", list(choices), default=current, key=f"peer_set_{ss.editor_version}",
        help="Auto-selected is the default for every company. The other sets re-rank the same candidates "
             "by a simpler rule (nothing is screened again); a hand-picked set exists for a few companies "
             "(peers_overrides.yaml, with its rationale). Compare them, then Build comps.")
    if picked_set and choices[picked_set] != ss.peer_set:
        try:
            switch_peer_set(choices[picked_set])
            st.rerun()
        except Exception as exc:
            show_error("Could not switch the peer set", exc)
    fit_slot = st.empty()                                  # filled once the ticked peers are known

with st.expander("Selection funnel and scoring method"):
    st.dataframe(pd.DataFrame(sel.funnel).rename(columns={"step": "Step", "count": "Companies",
                                                         "detail": "Detail"}), hide_index=True, width="stretch")
    st.markdown(score_method_text(sel.config))
    st.caption("Business similarity compares the companies' own business descriptions (sentence embeddings); "
               "1 = as close as the target's nearest neighbour, 0 = the median company in its sector. "
               "'Found via' shows how each candidate entered the pool: description, industry, industry group "
               "or peer-of-peer (neighbour of a close match).")

set_option = ss.set_option
base = candidates_frame(sel, params["n_peers"], ss.get("base_chosen"),
                        set_option if set_option.key != "auto" else None)
num = st.column_config.NumberColumn
edited = st.data_editor(
    base,
    key=f"peers_editor_{ss.editor_version}",
    hide_index=True,
    width="stretch",
    disabled=[c for c in base.columns if c != "Use"],
    column_config={
        "Use": st.column_config.CheckboxColumn("Use", help="Tick to include the company in the comps", pinned=True),
        "Ticker": st.column_config.TextColumn(pinned=True),
        "Mkt cap ($bn)": num(format="%.1f"),
        "Size vs target": num(format="%.2fx"),
        "Rev. growth": num(format="%.1f%%", help="Last quarter YoY (screening data)"),
        "EBITDA margin": num(format="%.1f%%"),
        **{c: num(format="%.1f") for c in SCORE_COLUMNS},
        "Score": num(format="%.1f"),
        **({set_option.value_label: num(format="%.2f", help=set_option.how)} if set_option.key != "auto" else {}),
        "Why / flags": st.column_config.TextColumn(width="large"),
    },
)
chosen = chosen_from_editor(edited)
if fit_slot is not None:
    # How the set was built, or "custom list (edited)" once the ticks differ from it; plus the pre-build fit line.
    edited_list = pipeline.same_peers(set_option, chosen) is None
    how = (f"**{CUSTOM_SET_LABEL[0].upper()}{CUSTOM_SET_LABEL[1:]}**: started from "
           f"{set_label(set_option, sel)}, then changed by hand." if edited_list else set_option.how)
    fit_slot.caption(f"{how}  \n{screen_fit_text(sel, chosen)}" if chosen else how)

if ss.recording:
    st.caption(f"**{len(chosen)} peers selected.** Use the checkboxes to adjust the recorded set.")
else:
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    add_text = c1.text_input("Add peers manually (company names or tickers, comma-separated)",
                             placeholder="e.g. Hermès, LVMH, CFR.SW", key=f"add_{ss.editor_version}")
    if c2.button("Add peers", width="stretch"):
        new, problems = resolve_peers(add_text, ss.ticker)
        for line in problems:
            st.warning(line)
        if new:
            try:
                run_selection(ss.ticker, params, include=list(dict.fromkeys(ss.include + new)),
                              chosen=list(dict.fromkeys(chosen + new)), peer_set=ss.peer_set)
                added = True
            except Exception as exc:
                added = False
                show_error(f"Could not add {', '.join(new)}", exc)
            if added and not problems:
                st.rerun()

    missing = [t for t in ss.include if t not in sel.candidates.index]
    st.caption(f"**{len(chosen)} peers selected.** Untick a row to remove a peer. Manually added peers are scored "
               "the same way and marked 'manually added'; curated peers are marked 'Curated'."
               + (f" Not found (no market data): {', '.join(missing)}." if missing else ""))

build = st.button("Build comps", type="primary", disabled=not chosen)
if (build or ss.pop("auto_build", False)) and chosen:
    try:
        run_build(chosen)
    except Exception as exc:
        ss.pop("run", None)
        unavailable(ss.ticker, exc, "Could not build the comps")

if "run" not in ss:
    steps_slot.html(theme.steps(2, reached=1))
    st.html(theme.footer(DISCLAIMER))
    st.stop()
steps_slot.html(theme.steps(3))

# ============================================================================================ step 2: build
from comps.ui import charts  # noqa: E402  (Plotly is only loaded once there is something to draw)

run = ss.run
res = run.result
target_cc = res.target
tname = target_cc.company.name or target_cc.ticker
st.divider()
st.subheader(f"2 · Comps for {tname} ({res.currency})", anchor="build")
if run.failures:
    st.caption("Dropped from this build · " + " · ".join(run.failures) + ". See Notes & flags for the reasons.")
if ss.run_peers != chosen or ss.run_settings != (res.currency if ss.recording else ss.currency, ss.include_leases):
    st.info("Peers or settings changed since this table was built: press **Build comps** to update it.")

fx_date = max(cc.company.fx.fx_date for cc in [res.target, *res.peers] if cc.company.fx)
source = "Stale snapshot · Yahoo Finance" if ss.recording else "Yahoo Finance"
st.caption(f"{source} · {target_cc.ticker} price on {target_cc.company.data_date:%d %b %Y} · "
           f"Latest market date {max(cc.company.data_date for cc in [target_cc, *res.peers]):%d %b %Y}")
st.caption(f"Peer set: {ss.run_set_label} · {res.currency} millions except per-share data and multiples · "
           f"FX rates of {fx_date:%d %b %Y} · leases {'included in' if res.config.include_leases else 'excluded from'} debt")
# One banner: is this peer set a fair yardstick? (includes the implied-price check of D-046)
check = ss.run_check
if check.level in ("poor", "caution"):
    headline, _, details = banner_markdown(check).partition("\n\n")      # the same text, split in two
    notice(check.level, headline, details.replace("\n\n", "\n"))
else:
    st.caption(f":material/check_circle: Comparability check: {check.message()}")

# Headline figures, all already computed on the result (no finance logic here). A bank or insurer is
# read on P/E, everything else on EV/EBITDA, the same rule as the comparability check.
head_key = "pe_ntm" if is_financial(res) else "ev_ebitda_ltm"
head_label = SPECS_BY_KEY[head_key].label.replace(" / ", "/")
head_stats, head_mult = res.stats[head_key], target_cc.multiples[head_key]
premium = premium_to_median(res, head_key)
N = theme.Num
tiles = [
    ("Market cap", N(target_cc.bridge.market_cap / 1e6, fmt_m(target_cc.bridge.market_cap), 1), f"{res.currency} m"),
    ("Enterprise value", N(target_cc.bridge.enterprise_value / 1e6, fmt_m(target_cc.bridge.enterprise_value), 1)
     if target_cc.bridge.enterprise_value is not None else "NM",
     f"{res.currency} m"),
    (f"Peer median {head_label}",
     N(head_stats.median, fmt_x(head_stats.median), 1, suffix="x") if head_stats.median is not None else "NM",
     f"{head_stats.n} peers in statistics"),
    (f"{target_cc.ticker} {head_label}",
     N(head_mult.value, fmt_x(head_mult.value), 1, suffix="x") if head_mult.value is not None else "NM",
     "" if premium is None else "in line with the peer median" if abs(premium) < 0.0005
     else f"{fmt_premium(premium)} {'discount to' if premium < 0 else 'premium to'} the peer median",
     "" if premium is None or abs(premium) < 0.0005 else ("pos" if premium < 0 else "neg")),
]
st.html(theme.kpi_row(tiles))


def bank_table(df: pd.DataFrame, css: pd.DataFrame | None = None, notes=None) -> None:
    """Table on solid surfaces (comps.ui.theme): sticky header and first column, separate statistics and target rows."""
    st.html(theme.bank_table_html(df, css=css, stats_rows=STAT_INDEX, notes=notes))


def left_out_by_click(ticker: str | None) -> None:
    """A click on a peer in a chart leaves it out of the list and rebuilds the comps."""
    if not ticker or ticker == ss.get("click_seen"):
        return
    ss.click_seen = ticker                                  # the chart keeps reporting the same click
    if ticker not in ss.run_peers or len(ss.run_peers) <= 1:
        return
    ss.left_out = list(dict.fromkeys([*ss.get("left_out", []), ticker]))
    ss.base_chosen = [t for t in ss.run_peers if t != ticker]
    ss.editor_version += 1
    ss.auto_build = True
    st.rerun()


col_a, col_b = st.columns(2)
with col_a, st.container(key="card_scatter"):
    x_labels = {"EBITDA margin": "margin", "Revenue growth": "growth"}
    x_pick = st.segmented_control("Valuation against", list(x_labels), default="EBITDA margin", key="scatter_x",
                                  help="EV / LTM EBITDA against the EBITDA margin or the expected revenue growth. "
                                       "Bubble size = market cap. Click a peer to leave it out.")
    scatter = charts.valuation_scatter(res, x_labels.get(x_pick or "EBITDA margin", "margin"))
    event = st.plotly_chart(scatter, key=f"scatter_{ss.chart_version}", on_select="rerun", selection_mode="points",
                            config=charts.PLOTLY_CONFIG, theme=None)
    omitted = scatter.layout.meta.get("omitted") if scatter.layout.meta else None
    st.caption("Click a peer to leave it out; the comps are rebuilt without it."
               + (f" Not drawn (no EV/EBITDA or no data for this axis): {', '.join(omitted)}." if omitted else ""))
    left_out_by_click(charts.clicked_ticker(event))
with col_b, st.container(key="card_strip"):
    st.markdown("**Each multiple: peers, peer median and the target**")
    strip = charts.multiples_strip(res)
    if strip is not None:
        st.plotly_chart(strip, key="strip", config=charts.PLOTLY_CONFIG, theme=None)
        st.caption("Band = 25th to 75th percentile · line = peer median · diamond = target · amber ring = left "
                   "out of the statistics.")
    else:
        st.caption("No multiple can be drawn for this set.")
if ss.get("left_out"):
    st.pills("Left out by you (click to bring back)", ss.left_out, key=f"back_{ss.run_id}", on_change=_bring_back,
             args=(f"back_{ss.run_id}",))

mult = multiples_frame(res)
tab_mult, tab_ev, tab_notes = st.tabs(["Multiples", "EV build-up", "Notes & flags"])
with tab_mult:
    bank_table(mult, css=multiples_css(res, mult), notes=cell_notes(res))
    foot = ["NM = not meaningful (negative or missing denominator). Amber = shown but left out of the statistics "
            "(* above the outlier cap, † captive finance or holding structure, § NTM consensus on a different "
            "basis); hover an amber value for the reason."]
    note = hidden_note(res)
    if note:
        foot.append(note)
    foot += table_footnotes(res)[1]
    st.caption("  \n".join(foot))
with tab_ev:
    st.markdown("**EV = Market cap + Total debt + Preferred + Minority interest − Cash.** Each component is "
                "converted from the company's reporting currency at the FX rate shown.")
    bank_table(ev_bridge_frame(res))
with tab_notes:
    notes = flags_list(res, run.failures)
    st.markdown("\n".join(f"- {n}" for n in notes) if notes else "No data flags.")

# ============================================================================================ step 3: value
st.divider()
st.subheader(f"3 · Peer-implied value of {tname}", anchor="value")


@st.fragment
def value_section() -> None:
    """Target price card, weights, football field and the Excel file. A fragment, so changing a weight
    redraws only this part of the page."""
    usable, _ = price_candidates(res)
    version = ss.get("weights_version", 0)
    card_slot = st.container()
    export_slot = st.container(key="workbook")
    col_chart, col_weights = st.columns([2, 1])
    with col_weights, st.container(key="card_weights"):
        st.markdown("**Weights**")
        raw = {}
        if usable:
            keys = {line.key: f"w_{line.key}_{ss.run_id}_{version}" for line in usable}
            for key, share in equal_weights(keys).items():          # first draw: equal weights
                ss.setdefault(keys[key], round(share, 1))
            for i, line in enumerate(usable):
                if i % 2 == 0:                                      # rows of two, so a phone keeps the order
                    grid = st.columns(2)
                raw[line.key] = grid[i % 2].number_input(
                    f"{line.label} (%)", min_value=0.0, max_value=100.0, step=5.0, format="%.1f",
                    key=keys[line.key], on_change=_rebalance, args=(line.key, keys),
                    help="Weight of this multiple in the peer-implied price. Change one and the others are "
                         "rescaled in proportion, so the weights always add up to 100%.")
            st.caption(f"Sum of weights: {sum(raw.values()):.0f}%")
            if st.button("Equal weights", key=f"w_reset_{ss.run_id}_{version}", width="stretch"):
                ss.weights_version = version + 1
                st.rerun(scope="fragment")
        # Untouched (or reset) inputs are the default equal-weight blend; anything else is a custom blend.
        equal = {k: round(v, 1) for k, v in equal_weights(raw).items()}
        weights = None if not raw or raw == equal or is_equal_weights(raw) else raw
        tp = target_price(res, weights)
        text = tp.weights_text()
        st.caption(text[0].upper() + text[1:] + ".")
        if is_financial(res):
            st.caption("Bank or insurer: only P/E is used, as in the comparability check.")
    with card_slot:
        warn = (check.level, check.headline) if check.level in ("caution", "poor") else None
        st.html(theme.target_card(tp, warn))
    with col_chart, st.container(key="card_football"):
        st.markdown("**How each multiple contributes**")
        field = charts.football_field(res, tp)
        if field is not None:
            st.plotly_chart(field, key="football", config=charts.PLOTLY_CONFIG, theme=None)
            st.caption("Bar = price at the peers' 25th to 75th percentile multiple · tick = at the median · "
                       "dashed line = current price · the first row is the weighted blend of the rows that "
                       "carry a weight.")
        else:
            st.caption("No multiple gives an implied price for this company.")

    st.markdown("**Multiples used and left out**")
    st.html(theme.bank_table_html(target_price_frame(tp), index_label="Multiple"))
    cross = cross_check_text(res)
    if cross:
        st.caption(cross)
    with st.expander("Implied valuation by multiple (table)"):
        st.markdown("Target value implied by the peers' 25th percentile, median and 75th percentile multiples. "
                    "Implied equity = implied EV − (debt + preferred + minority interest − cash); "
                    "price = equity ÷ shares, shown in the target's trading currency.")
        imp = implied_frame(res)
        bank_table(imp, css=implied_css(imp))

    # The workbook carries the same weights (blue input cells) and the blended price as a live formula.
    stamp = (ss.run_id, tuple(sorted((weights or {}).items())))
    if ss.get("xlsx", (None, None))[0] != stamp:
        ss.xlsx = (stamp, workbook_bytes(res, run.selection, run.failures, weights=weights, **run.export_options()))
    export_slot.download_button(
        "Download Excel",
        icon=":material/download:", on_click="ignore",
        data=ss.xlsx[1],
        file_name=("snapshot_" if ss.recording else "") + default_filename(res),
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )
    st.caption("The workbook has live formulas: blue = inputs, black = formulas. The weights are blue cells on the "
               "Implied Valuation sheet; change one and the peer-implied price recalculates. Open it in Excel "
               "(not a previewer) so the formulas calculate.")


value_section()
st.html(theme.footer(DISCLAIMER))
