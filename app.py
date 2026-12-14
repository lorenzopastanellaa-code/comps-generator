"""Streamlit UI: ticker -> editable peer list -> comps preview -> Excel download.

Launch from the project folder:   streamlit run app.py

Shareable links reproduce a view, e.g.  ?ticker=RACE.MI&peers=8&region=Europe&ccy=EUR&build=1

Flow (each step is a button, so nothing slow runs on every click):
  1. Sidebar: company name or ticker, region, size band, number of peers -> "Find peers".
     A name is looked up in the universe already in memory (comps/peers/search.py); if it could mean
     several companies the matches are listed and the user picks one.
  2. Ranked candidates with a 'Use' tick box; untick to remove, type tickers to add
  3. "Build comps" -> EV build-up, multiples, statistics, implied valuation, Excel download
"""

from __future__ import annotations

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
    from comps import style as S
    from comps.calc.multiples import CompsConfig
    from comps.output.excel import default_filename, workbook_bytes
    from comps.peers.embeddings import load_descriptions
    from comps.peers.select import score_method_text, select_peers
    from comps.peers.universe import REGION_CHOICES
    from comps.peers.search import NameIndex, Resolution
    from comps.reference import case_studies, curated_peers_for
    from comps.ui.view import (
        CUSTOM_SET_LABEL,
        DEFAULT_TICKER,
        SCORE_COLUMNS,
        STAT_INDEX,
        banner_markdown,
        candidates_frame,
        chosen_from_editor,
        ev_bridge_frame,
        flags_list,
        implied_css,
        implied_frame,
        link_query,
        multiples_css,
        multiples_frame,
        parse_link,
        parse_tickers,
        screen_fit_text,
        set_choices,
        set_label,
        table_footnotes,
        target_line,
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
TARGET_FILL = f"background-color: {S.css(S.TARGET_FILL)}"
STATS_FILL = f"background-color: {S.css(S.STATS_FILL)}"

st.set_page_config(page_title="Global Trading Comps", page_icon="📊", layout="wide")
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
        if svc._descriptions is pipeline._NOT_LOADED:      # tests inject their own (or None)
            svc._descriptions = shared_descriptions()
        ss.services = svc
    return ss.services


def show_error(prefix: str, exc: Exception) -> None:
    msg = str(exc)
    if any(k in msg.lower() for k in ("too many requests", "rate limit", "ratelimit", "429")):
        msg += " (Yahoo Finance is rate-limiting this server: wait a minute and try again.)"
    st.error(f"{prefix}: {msg}")


def run_selection(ticker: str, params: dict, include: list[str], chosen: list[str] | None,
                  peer_set: str = "default") -> None:
    """Screen peers. peer_set: default/auto = the automatic screen | curated = the hand-picked set, if any |
    industry/profile = an alternative set, picked from the automatic screen once it has run.

    The alternatives are worked out here, ONCE per screen, and kept in the session: switching between them
    afterwards only changes which peers are ticked (see switch_peer_set), it never screens again.
    A set that does not exist for this company falls back to the automatic one, with a visible note.
    """
    svc = services()
    n = params["n_peers"]
    cfg = pipeline.peer_config_for(n, params["band"], params["region"])
    wanted = "auto" if peer_set == "default" else peer_set
    note = None
    if wanted == "curated" and not curated_peers_for(ticker):
        note = f"There is no hand-picked peer set for {ticker}: showing the automatic set."
        wanted = "auto"
    curated = pipeline.resolve_curated(ticker, "curated") if wanted == "curated" else None
    with st.spinner(f"Screening peers for {ticker}… (first run for a sector can take a minute or two)"):
        sel = select_peers(ticker, cfg, include=include, universe=svc.universe, provider=svc.provider,
                           fx_provider=svc.fx_provider, curated=curated, descriptions=svc.descriptions)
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
    ss.selection, ss.ticker, ss.params, ss.include = sel, ticker, params, include
    ss.peer_set = wanted
    ss.alternatives, ss.set_option, ss.set_note = alternatives, option, note
    ss.base_chosen = chosen if chosen is not None else (list(option.tickers) if option.key != "auto" else None)
    ss.editor_version = ss.get("editor_version", 0) + 1    # fresh editor for the new candidate list
    ss.pop("run", None)
    _update_link(build=False)


def switch_peer_set(key: str) -> None:
    """Change the peer set. Between the automatic set and the alternatives nothing is screened again: the
    candidates are already scored, only the ticked peers and the table order change. The curated set
    comes from a different screen, so going to or from it screens again."""
    if (key == "curated") != (ss.selection.curated is not None):
        run_selection(ss.ticker, ss.params, include=ss.include, chosen=None, peer_set=key)
        return
    option, _ = pipeline.choose_peer_set(ss.selection, key, ss.params["n_peers"], ss.alternatives)
    ss.peer_set, ss.set_option, ss.set_note = key, option, None
    ss.base_chosen = list(option.tickers)
    ss.editor_version += 1
    ss.pop("run", None)
    _update_link(build=False)


def run_build(chosen: list[str]) -> None:
    # The run keeps its label only while the list is exactly the set's own peers; any hand edit makes it a
    # custom list (peer_set None), so the banner and the workbook never credit a rule with a list it did not make.
    used = pipeline.same_peers(ss.set_option, chosen)
    with st.spinner(f"Fetching financials for {ss.ticker} and {len(chosen)} peers…"):
        run = pipeline.build_from_tickers(ss.ticker, chosen, ss.currency,
                                          CompsConfig(include_leases=ss.include_leases),
                                          services().provider, services().fx_provider,
                                          peer_set=used, alternatives=ss.alternatives)
    run.selection = ss.selection
    ss.run, ss.run_peers = run, list(chosen)
    ss.run_check = run.comparability                       # worked out once, not on every rerun
    ss.run_set_label = set_label(used, ss.selection) if used else CUSTOM_SET_LABEL
    ss.run_settings = (ss.currency, ss.include_leases)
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
        if info.get("path") is None:
            failed.append(ticker)
            continue
        stale = info["status"] != "ok"
        label = f"{ticker}" + (f"  (from {info['as_of']})" if stale else "")
        st.download_button(
            label, data=info["path"].read_bytes(), key=f"daily_{ticker}",
            file_name=f"{ticker}_comps_{info['as_of']}.xlsx", icon=":material/download:", width="stretch",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            help=(f"Today's refresh failed ({info['error']}); this is the last good file." if stale
                  else f"Refreshed {info['as_of']}"),
        )
    if failed:
        st.caption("Not available today: " + ", ".join(failed))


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
        st.warning(f"{res.reason} Choose a company:")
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


def case_study_buttons(prefix: str) -> str | None:
    """One-click examples defined in peers_overrides.yaml (case_study); returns the ticker clicked."""
    clicked = None
    for cs in case_studies():
        if st.button(f"Case study: {cs.case_study}", key=f"{prefix}_case_{cs.ticker}", width="stretch",
                     help=f"Opens {cs.ticker} on the automatic screen, with the '{cs.label}' set one click away."):
            clicked = cs.ticker
    return clicked


link = parse_link(st.query_params.to_dict(), REGION_CHOICES, CURRENCIES)
# A link is acted on only when the session opens; later the app itself keeps the URL in sync.
open_from_link = bool(link["ticker"]) and "session_started" not in ss
ss.session_started = True

# ============================================================================================ sidebar
with st.sidebar:
    st.header("Target & filters")
    with st.form("setup"):
        ticker_in = st.text_input("Company or ticker", value=ss.get("ticker", link["ticker"] or DEFAULT_TICKER),
                                  max_chars=80,     # a name or a ticker, never a pasted paragraph
                                  help="Type a company name (Ferrari, Nestle, LVMH) or a Yahoo ticker "
                                       "(AAPL, RACE.MI, NESN.SW, 7203.T). Names are matched ignoring case, "
                                       "accents and legal suffixes.")
        region = st.selectbox("Peer region", REGION_CHOICES, index=REGION_CHOICES.index(link["region"]))
        c1, c2 = st.columns(2)
        band_lo = c1.number_input("Size band low (x)", min_value=0.05, max_value=0.95, value=link["band"][0],
                                  step=0.05, format="%.2f")
        band_hi = c2.number_input("Size band high (x)", min_value=1.5, max_value=20.0, value=link["band"][1],
                                  step=0.5, format="%.1f")
        n_peers = st.slider("Number of peers", min_value=3, max_value=25, value=link["n_peers"])
        submitted = st.form_submit_button("Find peers", type="primary", width="stretch")
    # What should be screened on this run: (ticker, peer set), set by the form or by a button below.
    request: tuple[str, str] | None = None
    if submitted:
        if not ticker_in.strip():
            ss.pop("lookup", None)
            st.error("Enter a company name or a ticker")
        else:
            ss.lookup = services().name_index.resolve(ticker_in)
            if ss.lookup.status == "resolved":
                request = (ss.lookup.ticker, "default")
    picked = render_lookup("side")
    example = case_study_buttons("side")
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
            "Trading comparables for any listed company worldwide.\n\n"
            "- **EV** = market cap + total debt (incl. leases) + preferred + minority interest − cash\n"
            "- **LTM** = last four reported quarters; **NTM** = time-weighted blend of current and next "
            "fiscal-year consensus\n"
            "- One reporting currency, one FX date for every figure\n"
            "- Negative or missing denominators → **NM**; outliers above the cap are shown but excluded "
            "from the statistics\n\n"
            "Data: Yahoo Finance via `yfinance` (unofficial, can be incomplete or delayed), cached 24h. "
            "Size band = peer market cap ÷ target market cap in USD.\n\n"
            "*Educational project, not investment advice.*"
        )

# Valuation settings apply at build time, so they can change without re-screening.
ss.currency, ss.include_leases = currency, include_leases

form_params = {"n_peers": n_peers, "band": (band_lo, band_hi), "region": region}


def screen_request(ticker: str, peer_set: str, rerun: bool) -> None:
    """Screen `ticker` with the sidebar settings; rerun so the search box shows the resolved ticker."""
    try:
        run_selection(ticker, form_params, include=[], chosen=None, peer_set=peer_set)
    except Exception as exc:
        ss.pop("selection", None)
        show_error(f"Could not screen peers for {ticker}", exc)
        return
    if rerun:
        st.rerun()


if picked or example:
    ss.pop("lookup", None)                                    # the user has chosen: nothing left to ask
    screen_request(picked or example, "auto" if example else "default", rerun=True)
elif request:
    screen_request(request[0], request[1], rerun=ticker_in.strip().upper() != request[0])
elif open_from_link:
    # Opened from a shareable link: run the same steps a user would click through.
    try:
        run_selection(link["ticker"], {"n_peers": link["n_peers"], "band": link["band"], "region": link["region"]},
                      include=[], chosen=None, peer_set=link["set"])
        if link["build"]:
            run_build(list(ss.set_option.tickers))
    except Exception as exc:
        show_error(f"Could not load {link['ticker']}", exc)

st.title("Global Trading Comps")

if "selection" not in ss:
    main_pick = render_lookup("main")
    st.markdown(
        "Type a company name or a ticker on the left and press **Find peers**.\n\n"
        "1. Candidates are found by business description (what the company says it does), by industry, and "
        "through the neighbours of the closest matches, within the size band and region. They are ranked by a "
        "transparent 0–100 score: business similarity, classification, EBITDA margin, growth and size.\n"
        "2. You can untick peers or add your own.\n"
        "3. **Build comps** fetches the financials, converts everything to one currency at one date, builds "
        "EV = market cap + debt + preferred + minority interest − cash, and computes EV/Revenue, EV/EBITDA, "
        "EV/EBIT and P/E (LTM and NTM). You can download it as a formatted Excel file with live formulas."
    )
    main_example = case_study_buttons("main")
    if main_pick or main_example:
        ss.pop("lookup", None)
        screen_request(main_pick or main_example, "auto" if main_example else "default", rerun=True)
    st.stop()

sel = ss.selection
params = ss.params

# ============================================================================================ step 1: peers
st.subheader(f"1 · Peers for {sel.target.name}")
st.caption(target_line(sel))
for w in sel.warnings:
    st.warning(w)
if sel.target.screening.flags:
    st.warning("Target data flags: " + "; ".join(sel.target.screening.flags))

if ss.get("set_note"):
    st.info(ss.set_note)
curated_set = curated_peers_for(ss.ticker)
fit_slot = None
if ss.alternatives or curated_set:
    # Show the peer-selection judgment, not just the automatic result (D-045): the other sets are one click away.
    choices = set_choices(ss.alternatives, f"{curated_set.label} (curated)" if curated_set else None)
    current = next(label for label, key in choices.items() if key == ss.peer_set)
    picked = st.segmented_control(
        "Peer set", list(choices), default=current, key=f"peer_set_{ss.editor_version}",
        help="Auto-selected is the default for every company. The other sets re-rank the same candidates "
             "by a simpler rule (nothing is screened again); a hand-picked set exists for a few companies "
             "(peers_overrides.yaml, with its rationale). Compare them, then Build comps.")
    if picked and choices[picked] != ss.peer_set:
        try:
            switch_peer_set(choices[picked])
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
        "Use": st.column_config.CheckboxColumn("Use", help="Tick to include the company in the comps"),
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

c1, c2 = st.columns([3, 1])
add_text = c1.text_input("Add peers manually (comma-separated tickers)", placeholder="e.g. RMS.PA, MC.PA, CFR.SW",
                         key=f"add_{ss.editor_version}")
c2.write("")
c2.write("")
if c2.button("Add peers", width="stretch"):
    new = [t for t in parse_tickers(add_text) if t != ss.ticker]
    if new:
        try:
            run_selection(ss.ticker, params, include=list(dict.fromkeys(ss.include + new)),
                          chosen=list(dict.fromkeys(chosen + new)), peer_set=ss.peer_set)
            added = True
        except Exception as exc:
            added = False
            show_error(f"Could not add {', '.join(new)}", exc)
        if added:
            st.rerun()

missing = [t for t in ss.include if t not in sel.candidates.index]
st.caption(f"**{len(chosen)} peers selected.** Untick a row to remove a peer. Manually added peers are scored "
           "the same way and marked 'manually added'; curated peers are marked 'Curated'."
           + (f" Not found (no market data): {', '.join(missing)}." if missing else ""))

build = st.button("Build comps", type="primary", disabled=not chosen)
if build:
    try:
        run_build(chosen)
    except Exception as exc:
        ss.pop("run", None)
        show_error("Could not build the comps", exc)

if "run" not in ss:
    st.stop()

# ============================================================================================ step 2: comps
run = ss.run
res = run.result
st.divider()
st.subheader(f"2 · Comps for {res.target.company.name} ({res.currency})")
if ss.run_peers != chosen or ss.run_settings != (ss.currency, ss.include_leases):
    st.info("Peers or settings changed since this table was built: press **Build comps** to update it.")

st.caption(f"Peer set: {ss.run_set_label}")
fx_date = max(cc.company.fx.fx_date for cc in [res.target, *res.peers] if cc.company.fx)
st.caption(f"{res.currency} millions except per-share data and multiples · all figures converted at FX rates of "
           f"{fx_date:%d %b %Y} · leases {'included in' if res.config.include_leases else 'excluded from'} debt · "
           "NM = not meaningful (negative or missing denominator) · amber = excluded from the statistics "
           "(* above the outlier cap, † captive finance; see the footnotes under the table)")
# One banner: is this peer set a fair yardstick? (includes the implied-price check of D-046)
check = ss.run_check
if check.level == "poor":
    st.error(banner_markdown(check), icon=":material/error:")
elif check.level == "caution":
    st.warning(banner_markdown(check), icon=":material/warning:")
else:
    st.caption(f":material/check_circle: Comparability check: {check.message()}")

mult = multiples_frame(res)


def _style_rows(row: pd.Series) -> list[str]:
    if row.name in STAT_INDEX:
        return [STATS_FILL] * len(row)
    if str(row.name).endswith("(target)"):
        return [TARGET_FILL + "; font-weight: bold"] * len(row)
    return [""] * len(row)


TEXT_COLS = {"Company", "Country", "Orig. ccy", "Data date", "FYE"}
TABLE_CSS = """<style>
.bank {border-collapse: collapse; font-size: 0.82rem; width: 100%; font-variant-numeric: tabular-nums;}
.bank th, .bank td {padding: 4px 8px; border-bottom: 1px solid #""" + S.GRID + """; white-space: nowrap;}
.bank thead th {background: #""" + S.NAVY + """; color: #FFFFFF; font-weight: 600; text-align: right; vertical-align: bottom;}
.bank thead th.txt, .bank tbody th {text-align: left;}
.bank tbody th {font-weight: 500; color: #404040;}
.bank td {text-align: right;}
.bank td.txt {text-align: left;}
.wrap {overflow-x: auto;}
</style>"""


def bank_table(df: pd.DataFrame, highlight: bool = False, css: pd.DataFrame | None = None) -> None:
    """HTML table in the Excel house style: navy header, numbers right-aligned, stats grey, target blue."""
    sty = df.style.hide(axis="index", names=True)       # one header row, like the Excel
    if highlight:
        sty = sty.apply(_style_rows, axis=1)
    if css is not None:                                  # meaning-only cell colours (same palette as Excel)
        sty = sty.apply(lambda _: css, axis=None)
    text = [c for c in df.columns if c in TEXT_COLS]
    sty = sty.set_table_attributes('class="bank"').set_td_classes(
        pd.DataFrame([["txt" if c in TEXT_COLS else "" for c in df.columns]] * len(df),
                     index=df.index, columns=df.columns))
    sty = sty.set_table_styles({c: [{"selector": "th", "props": "text-align: left;"}] for c in text},
                               overwrite=False)
    st.html(TABLE_CSS + f'<div class="wrap">{sty.to_html()}</div>')


tab_mult, tab_ev, tab_imp, tab_notes = st.tabs(["Multiples", "EV build-up", "Implied valuation", "Notes & flags"])
with tab_mult:
    bank_table(mult, highlight=True, css=multiples_css(res, mult))
    _, notes_lines = table_footnotes(res)
    if notes_lines:
        st.caption("  \n".join(notes_lines))
with tab_ev:
    st.markdown("**EV = Market cap + Total debt + Preferred + Minority interest − Cash.** Each component is "
                "converted from the company's reporting currency at the FX rate shown.")
    bank_table(ev_bridge_frame(res), highlight=True)
with tab_imp:
    st.markdown("Target value implied by the peers' 25th percentile, median and 75th percentile multiples. "
                "Implied equity = implied EV − (debt + preferred + minority interest − cash); "
                "price = equity ÷ shares, shown in the target's trading currency.")
    imp = implied_frame(res)
    bank_table(imp, css=implied_css(imp))
with tab_notes:
    notes = flags_list(res, run.failures)
    st.markdown("\n".join(f"- {n}" for n in notes) if notes else "No data flags.")

st.download_button(
    "Download Excel",
    data=workbook_bytes(res, run.selection, run.failures, **run.export_options()),
    file_name=default_filename(res),
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    type="primary",
)
st.caption("The workbook has live formulas: blue = inputs, black = formulas. Open it in Excel (not a previewer) "
           "so the formulas calculate.")
