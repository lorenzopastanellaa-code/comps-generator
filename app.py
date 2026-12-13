"""Streamlit UI: ticker -> editable peer list -> comps preview -> Excel download.

Launch from the project folder:   streamlit run app.py

Flow (each step is a button, so nothing slow runs on every click):
  1. Sidebar: ticker, reporting currency, region, size band, number of peers -> "Find peers"
  2. Ranked candidates with a 'Use' tick box; untick to remove, type tickers to add
  3. "Build comps" -> EV build-up, multiples, statistics, implied valuation, Excel download
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

import comps.pipeline as pipeline
from comps.calc.multiples import CompsConfig
from comps.data.fetch import DataFetchError
from comps.data.fx import FxError
from comps.output.excel import default_filename, workbook_bytes
from comps.peers.select import PeerSelectionError, select_peers
from comps.peers.universe import REGION_CHOICES
from comps.ui.view import (
    STAT_INDEX,
    candidates_frame,
    chosen_from_editor,
    ev_bridge_frame,
    flags_list,
    implied_frame,
    multiples_frame,
    parse_tickers,
    target_line,
)

CURRENCIES = ["USD", "EUR", "GBP", "CHF", "JPY", "CNY", "HKD", "CAD", "AUD", "SEK", "NOK", "DKK", "INR", "KRW", "BRL"]
ERRORS = (PeerSelectionError, DataFetchError, FxError, ValueError)
TARGET_FILL, STATS_FILL = "background-color: #DDEBF7", "background-color: #F2F2F2"

st.set_page_config(page_title="Global Trading Comps", page_icon="📊", layout="wide")
ss = st.session_state


def services() -> pipeline.Services:
    """One data layer per browser session (yfinance by default; swappable, D-001)."""
    if "services" not in ss:
        ss.services = pipeline.default_services()
    return ss.services


def run_selection(ticker: str, params: dict, include: list[str], chosen: list[str] | None) -> None:
    svc = services()
    cfg = pipeline.peer_config_for(params["n_peers"], params["band"], params["region"])
    with st.spinner(f"Screening peers for {ticker}… (first run for a sector can take a minute or two)"):
        sel = select_peers(ticker, cfg, include=include, universe=svc.universe, provider=svc.provider,
                           fx_provider=svc.fx_provider)
    ss.selection, ss.ticker, ss.params, ss.include = sel, ticker, params, include
    ss.base_chosen = chosen
    ss.editor_version = ss.get("editor_version", 0) + 1    # fresh editor for the new candidate list
    ss.pop("run", None)


# ============================================================================================ sidebar
with st.sidebar:
    st.header("Target & filters")
    with st.form("setup"):
        ticker_in = st.text_input("Ticker (Yahoo format)", value=ss.get("ticker", "RACE.MI"),
                                  help="Examples: AAPL, RACE.MI (Milan), NESN.SW (Swiss), 7203.T (Tokyo), HSBA.L")
        region = st.selectbox("Peer region", REGION_CHOICES, index=0)
        c1, c2 = st.columns(2)
        band_lo = c1.number_input("Size band low (x)", min_value=0.05, max_value=0.95, value=0.25, step=0.05,
                                  format="%.2f")
        band_hi = c2.number_input("Size band high (x)", min_value=1.5, max_value=20.0, value=4.0, step=0.5,
                                  format="%.1f")
        n_peers = st.slider("Number of peers", min_value=3, max_value=25, value=10)
        submitted = st.form_submit_button("Find peers", type="primary", width="stretch")
    st.header("Valuation settings")
    currency = st.selectbox("Reporting currency", CURRENCIES, index=0,
                            help="Every figure is converted to this currency at one FX date.")
    include_leases = st.checkbox("Count lease liabilities as debt", value=True,
                                 help="Default (D-025). Untick to compare US GAAP and IFRS lessees on a "
                                      "pre-lease basis.")
    st.caption("Valuation settings apply when you press Build comps; no need to re-screen peers. ")
    st.caption("Size band = peer market cap ÷ target market cap, in USD at today's FX. "
               "Data: Yahoo Finance (unofficial, can be incomplete); cached 24h.")

if submitted:
    tk = ticker_in.strip().upper()
    if not tk:
        st.sidebar.error("Enter a ticker")
    else:
        try:
            run_selection(tk, {"n_peers": n_peers, "band": (band_lo, band_hi), "region": region},
                          include=[], chosen=None)
        except ERRORS as exc:
            ss.pop("selection", None)
            st.error(f"Could not screen peers for {tk}: {exc}")
# Valuation settings apply at build time, so they can change without re-screening.
ss.currency, ss.include_leases = currency, include_leases

st.title("Global Trading Comps")

if "selection" not in ss:
    st.markdown(
        "Enter a ticker on the left and press **Find peers**.\n\n"
        "1. Peers are picked from the same industry first (widening to industry group, then sector), within the "
        "size band and region, and ranked by a transparent 0–100 similarity score.\n"
        "2. You can untick peers or add your own.\n"
        "3. **Build comps** fetches the financials, converts everything to one currency at one date, builds "
        "EV = market cap + debt + preferred + minority interest − cash, and computes EV/Revenue, EV/EBITDA, "
        "EV/EBIT and P/E (LTM and NTM). You can download it as a formatted Excel file with live formulas."
    )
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

with st.expander("Selection funnel and scoring method"):
    st.dataframe(pd.DataFrame(sel.funnel).rename(columns={
        "tier": "Tier", "value": "Classification", "in_classification": "In class",
        "in_size_buckets": "In size buckets", "with_market_data": "With market data",
        "cumulative_in_size_band": "In size band (cumulative)"}), hide_index=True, width="stretch")
    st.markdown("**Score (0–100)** = industry match (same industry 40 / industry group 25 / sector 10) "
                "+ size closeness 20 (log scale) + revenue growth similarity 20 + EBITDA margin similarity 20. "
                "Missing data scores 0, so a peer is never rewarded for gaps.")

base = candidates_frame(sel, params["n_peers"], ss.get("base_chosen"))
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
        "Industry pts": num(format="%.0f"),
        "Size pts": num(format="%.1f"),
        "Growth pts": num(format="%.1f"),
        "Margin pts": num(format="%.1f"),
        "Score": num(format="%.1f"),
        "Why / flags": st.column_config.TextColumn(width="large"),
    },
)
chosen = chosen_from_editor(edited)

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
                          chosen=list(dict.fromkeys(chosen + new)))
            st.rerun()
        except ERRORS as exc:
            st.error(f"Could not add {', '.join(new)}: {exc}")

missing = [t for t in ss.include if t not in sel.candidates.index]
st.caption(f"**{len(chosen)} peers selected.** Untick a row to remove a peer. Manually added peers are scored "
           "the same way and marked 'manually added'."
           + (f" Not found (no market data): {', '.join(missing)}." if missing else ""))

build = st.button("Build comps", type="primary", disabled=not chosen)
if build:
    try:
        with st.spinner(f"Fetching financials for {ss.ticker} and {len(chosen)} peers…"):
            run = pipeline.build_from_tickers(ss.ticker, chosen, ss.currency,
                                              CompsConfig(include_leases=ss.include_leases),
                                              services().provider, services().fx_provider)
        run.selection = sel
        ss.run, ss.run_peers = run, list(chosen)
        ss.run_settings = (ss.currency, ss.include_leases)
    except ERRORS as exc:
        ss.pop("run", None)
        st.error(f"Could not build the comps: {exc}")

if "run" not in ss:
    st.stop()

# ============================================================================================ step 2: comps
run = ss.run
res = run.result
st.divider()
st.subheader(f"2 · Comps for {res.target.company.name} ({res.currency})")
if ss.run_peers != chosen or ss.run_settings != (ss.currency, ss.include_leases):
    st.info("Peers or settings changed since this table was built: press **Build comps** to update it.")

fx_date = max(cc.company.fx.fx_date for cc in [res.target, *res.peers] if cc.company.fx)
st.caption(f"{res.currency} millions except per-share data and multiples · all figures converted at FX rates of "
           f"{fx_date:%d %b %Y} · leases {'included in' if res.config.include_leases else 'excluded from'} debt · "
           "NM = not meaningful (negative or missing denominator) · * = above outlier cap, excluded from "
           "statistics")

mult = multiples_frame(res)


def _style_rows(row: pd.Series) -> list[str]:
    if row.name in STAT_INDEX:
        return [STATS_FILL] * len(row)
    if str(row.name).endswith("(target)"):
        return [TARGET_FILL + "; font-weight: bold"] * len(row)
    return [""] * len(row)


tab_mult, tab_ev, tab_imp, tab_notes = st.tabs(["Multiples", "EV build-up", "Implied valuation", "Notes & flags"])
with tab_mult:
    st.dataframe(mult.style.apply(_style_rows, axis=1), width="stretch", height=38 * (len(mult) + 1))
with tab_ev:
    st.markdown("**EV = Market cap + Total debt + Preferred + Minority interest − Cash.** Each component is "
                "converted from the company's reporting currency at the FX rate shown.")
    st.dataframe(ev_bridge_frame(res), width="stretch")
with tab_imp:
    st.markdown("Target value implied by the peers' 25th percentile, median and 75th percentile multiples. "
                "Implied equity = implied EV − (debt + preferred + minority interest − cash); "
                "price = equity ÷ shares, shown in the target's trading currency.")
    st.dataframe(implied_frame(res), width="stretch")
with tab_notes:
    notes = flags_list(res, run.failures)
    st.markdown("\n".join(f"- {n}" for n in notes) if notes else "No data flags.")

st.download_button(
    "Download Excel",
    data=workbook_bytes(res, run.selection, run.failures),
    file_name=default_filename(res),
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    type="primary",
)
st.caption("The workbook has live formulas: blue = inputs, black = formulas. Open it in Excel (not a previewer) "
           "so the formulas calculate.")
