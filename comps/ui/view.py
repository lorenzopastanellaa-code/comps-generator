"""Turn selection / comps results into display tables.

Pure pandas, no Streamlit, so the CLI and the app show exactly the same numbers and every helper is
unit-tested. Display strings follow the Excel conventions: millions to 1 decimal, multiples 0.0x,
"NM" for not meaningful, "*" for an outlier above its cap (excluded from the statistics).
"""

from __future__ import annotations

import math
import re

import pandas as pd

from comps import style as S
from comps.calc.comparability import OK, ComparabilityCheck, assess_screen
from comps.calc.multiples import (
    EV_MARK,
    MULTIPLE_SPECS,
    NM,
    NTM_MARK,
    SPECS_BY_KEY,
    CompanyComps,
    CompsResult,
    MultipleSpec,
    SummaryStats,
)
from comps.calc.target_price import TargetPrice
from comps.peers.alternatives import PeerSetOption
from comps.peers.select import SCORE_COMPONENTS, PeerSelection
from comps.pipeline import AUTO_SET_LABEL, CompsRun

# Company pre-filled in the search box. A UI default only (the screen has no per-ticker logic): the
# company with the best benchmark precision and valuation fit on the automatic screen (D-057).
DEFAULT_TICKER = "ULVR.L"

# One-click examples on the landing page: (label, ticker). A UI convenience only; the companies get
# exactly the same automatic screen as any other (no per-ticker logic anywhere behind them).
EXAMPLES = (("Unilever", "ULVR.L"), ("ASML", "ASML.AS"), ("Ferrari", "RACE.MI"), ("Apple", "AAPL"),
            ("Toyota", "7203.T"), ("LVMH", "MC.PA"))

STAT_DISPLAY = [("max", "Max"), ("p75", "75th percentile"), ("mean", "Mean"), ("median", "Median"),
                ("p25", "25th percentile"), ("min", "Min")]
MULT_LABELS = {s.key: s.label for s in MULTIPLE_SPECS}
N_LABEL = "Peers in statistics"
PREMIUM_LABEL = "Premium / (discount) to median"
STAT_INDEX = [label for _, label in STAT_DISPLAY] + [N_LABEL]

# Same meaning-only colours as the Excel (comps/style.py)
NM_CSS = f"color: {S.css(S.NM_GREY)}; font-style: italic"
OUTLIER_CSS = f"background-color: {S.css(S.OUTLIER)}"
DISCOUNT_CSS = f"color: {S.css(S.POSITIVE)}"
PREMIUM_CSS = f"color: {S.css(S.NEGATIVE)}"
DISCOUNT_FILL_CSS = f"color: {S.css(S.POSITIVE)}; background-color: {S.css(S.POSITIVE_FILL)}; font-weight: bold"
PREMIUM_FILL_CSS = f"color: {S.css(S.NEGATIVE)}; background-color: {S.css(S.NEGATIVE_FILL)}; font-weight: bold"


def premium_to_median(result: CompsResult, key: str) -> float | None:
    """Target multiple vs the peer median: -0.20 = 20% discount (cheaper than peers), +0.20 = premium."""
    if result.target is None:
        return None
    m, med = result.target.multiples[key].value, result.stats[key].median
    return None if m is None or not med else m / med - 1


def fmt_premium(v: float | None) -> str:
    return NM if v is None else (f"({abs(v) * 100:.1f}%)" if v < 0 else f"{v * 100:.1f}%")


# ----------------------------------------------------------------------------------- inputs

def parse_tickers(text: str | None) -> list[str]:
    """'mc.pa, RMS.PA  cfr.sw;KER.PA' -> ['MC.PA', 'RMS.PA', 'CFR.SW', 'KER.PA'] (deduped, order kept)."""
    if not text:
        return []
    parts = [p.strip().upper() for p in re.split(r"[,;\s]+", text)]
    return list(dict.fromkeys(p for p in parts if p))


# ----------------------------------------------------------------------------------- formatting

def _missing(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def fmt_m(v: float | None) -> str:
    """Absolute amount -> millions, 1 decimal, negatives in brackets."""
    if _missing(v):
        return "n/a"
    x = v / 1e6
    return f"({abs(x):,.1f})" if x < 0 else f"{x:,.1f}"


def fmt_x(v: float | None) -> str:
    return NM if _missing(v) else f"{v:.1f}x"


def fmt_pct(v: float | None) -> str:
    return "n/a" if _missing(v) else f"{v * 100:.1f}%"


def fmt_price(v: float | None) -> str:
    return "n/a" if _missing(v) else f"{v:,.2f}"


# ----------------------------------------------------------------------------------- peer selection

def target_line(sel: PeerSelection) -> str:
    t, cfg = sel.target, sel.config
    lo_x, hi_x = sel.band_x
    lo_usd, hi_usd = sel.band_usd
    return (f"{t.name} ({t.ticker}) | {t.country} | {t.sector} > {t.industry_group} > {t.industry} | "
            f"market cap ${t.market_cap_usd / 1e9:,.1f}bn | size band {lo_x:.2g}x–{hi_x:g}x "
            f"(${lo_usd / 1e9:,.1f}bn–${hi_usd / 1e9:,.1f}bn"
            f"{', size floor applied' if sel.size_floor_applied else ''}) | region {cfg.region}")


SCORE_COLUMNS = [f"{label} pts" for _, label, _ in SCORE_COMPONENTS]
CANDIDATE_COLUMNS = ["Use", "Ticker", "Company", "Country", "Match", "Found via", "Industry", "Mkt cap ($bn)",
                     "Size vs target", "Rev. growth", "EBITDA margin", *SCORE_COLUMNS, "Score", "Why / flags"]


def candidates_frame(sel: PeerSelection, n: int, chosen: list[str] | None = None,
                     option: PeerSetOption | None = None) -> pd.DataFrame:
    """Every candidate that passed the filters, with a 'Use' tick box.

    By default the top n (manual additions first) are ticked; pass `chosen` to keep the user's ticks.
    Pass an alternative `option` to tick (and list first) that set's peers instead and to add its rule
    column (named by option.value_label, e.g. "Size closeness (0-1)"). Ticked rows come first, then the
    rest by score. Numbers stay numeric (the UI formats them).
    """
    cands = sel.candidates
    default = list(option.tickers) if option is not None else list(sel.top(n).index)
    use = default if chosen is None else [t for t in chosen if t in cands.index]
    order = use + [t for t in cands.index if t not in use]
    rule = option.frame["rule_value"] if option is not None and option.key != "auto" else None
    rows = []
    for sym in order:
        r = cands.loc[sym]
        why = r["rationale"] + (f" | FLAG: {r['flags']}" if r["flags"] else "")
        row = [sym in use, sym, r["name"], r["country"], r["match"], r["route"], r["industry"],
               r["market_cap_usd"] / 1e9, r["size_x"],
               None if _missing(r["revenue_growth"]) else r["revenue_growth"] * 100,
               None if _missing(r["ebitda_margin"]) else r["ebitda_margin"] * 100,
               *[r[c] for c, _, _ in SCORE_COMPONENTS], r["score"]]
        if rule is not None:
            row.append(rule.get(sym))        # None for peers outside the set (their rule value is not computed)
        rows.append(row + [why])
    columns = CANDIDATE_COLUMNS[:-1] + ([option.value_label] if rule is not None else []) + CANDIDATE_COLUMNS[-1:]
    return pd.DataFrame(rows, columns=columns)


def chosen_from_editor(df: pd.DataFrame) -> list[str]:
    """Tickers ticked in the (edited) candidates table, in display order."""
    if df is None or df.empty:
        return []
    return [str(t) for t in df.loc[df["Use"].fillna(False).astype(bool), "Ticker"]]


# ----------------------------------------------------------------------------------- comps tables

def _companies(result: CompsResult) -> list[CompanyComps]:
    return list(result.peers) + ([result.target] if result.target else [])


def visible_specs(result: CompsResult) -> list[MultipleSpec]:
    """The multiples at least one company in the table (any peer, or the target) has a value for.

    A multiple that is NM for everybody (the data source has no NTM EBITDA / EBIT consensus) would be a
    wall of NM with no peers in its statistics, so it is not shown. Order = MULTIPLE_SPECS order.
    """
    cos = _companies(result)
    return [s for s in MULTIPLE_SPECS if any(cc.multiples[s.key].value is not None for cc in cos)]


# The pair the data source cannot provide: no consensus EBITDA or EBIT estimates.
_NO_CONSENSUS_KEYS = {"ev_ebitda_ntm", "ev_ebit_ntm"}


def hidden_note(result: CompsResult) -> str | None:
    """One line naming the multiples left out of the tables because they are NM for every company."""
    shown = {s.key for s in visible_specs(result)}
    hidden = [s for s in MULTIPLE_SPECS if s.key not in shown]
    if not hidden:
        return None
    labels = [s.label for s in hidden]
    names = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]
    if all(s.key in _NO_CONSENSUS_KEYS for s in hidden):
        why = ("The data source has no consensus EBITDA or EBIT estimates, so these multiples are not "
               "meaningful for any company in the table.")
    else:
        why = "No company in the table has the data for these multiples."
    return f"Not shown: {names}. {why}"


def _stat_cells(stats: dict[str, SummaryStats], attr: str, specs=MULTIPLE_SPECS) -> list[str]:
    return [fmt_x(stats[s.key].get(attr)) for s in specs]


def table_footnotes(result: CompsResult) -> tuple[dict[str, str], list[str]]:
    """Footnote letter per company with a multiple left out of the statistics, and the footnote text.

    Shown inline in the comps table (letter next to the name, amber cell), like the Excel.
    """
    letters: dict[str, str] = {}
    lines: list[str] = []
    for cc in _companies(result):
        reasons = []
        outliers = [f"{s.label} {cc.multiples[s.key].value:.1f}x" for s in MULTIPLE_SPECS
                    if cc.multiples[s.key].outlier]
        if outliers:
            reasons.append("above the outlier cap (" + ", ".join(outliers) + ")")
        # EV multiples left out because consolidated EV is not comparable (the dagger mark)
        ev_left = next((m.excluded for m in cc.multiples.values() if m.excluded and m.mark == EV_MARK), None)
        if ev_left and cc.holding and ev_left == "holding structure":
            reasons.append(f"{cc.holding}: EV counts the minorities at book value, so EV multiples are "
                           f"understated (†)")
        elif ev_left:
            reasons.append(f"{ev_left}: EV includes the finance arm's debt, so EV multiples are overstated (†)")
        # EV / NTM multiples left out because the consensus describes a different business (section mark)
        ntm_left = next((m.excluded for m in cc.multiples.values() if m.excluded and m.mark == NTM_MARK), None)
        if ntm_left:
            reasons.append(f"{cc.ntm_basis or ntm_left}: EV / NTM multiples are on a different basis from the "
                           f"accounts (§); P/E NTM still counts")
        if not reasons:
            continue
        letter = f"({chr(ord('a') + len(letters))})"
        letters[cc.ticker] = letter
        in_stats = "" if cc is result.target else "; excluded from the statistics"
        lines.append(f"{letter} {cc.company.name}: " + "; ".join(reasons) + in_stats + ".")
    return letters, lines


def multiples_frame(result: CompsResult) -> pd.DataFrame:
    """Peers, then Max / 75th / Mean / Median / 25th / Min / N, then the target (like the Excel).

    Index: peer tickers, stat labels (STAT_INDEX), "<TICKER> (target)". Unique, so it can be styled.
    """
    rows, index = [], []
    letters, _ = table_footnotes(result)
    specs = visible_specs(result)       # multiples that are NM for every company are not shown

    def company_row(cc: CompanyComps) -> list[str]:
        name = (cc.company.name or cc.ticker) + (f" {letters[cc.ticker]}" if cc.ticker in letters else "")
        cells = [name, cc.company.country or "", fmt_m(cc.bridge.market_cap),
                 fmt_m(cc.bridge.enterprise_value)]
        return cells + [m.display() for m in (cc.multiples[s.key] for s in specs)]

    for cc in result.peers:
        rows.append(company_row(cc))
        index.append(cc.ticker)
    for attr, label in STAT_DISPLAY:
        rows.append(["", "", "", ""] + _stat_cells(result.stats, attr, specs))
        index.append(label)
    rows.append(["", "", "", ""] + [str(result.stats[s.key].n) for s in specs])
    index.append(N_LABEL)
    if result.target:
        rows.append(company_row(result.target))
        index.append(f"{result.target.ticker} (target)")
        rows.append(["", "", "", ""] + [fmt_premium(premium_to_median(result, s.key)) for s in specs])
        index.append(PREMIUM_LABEL)
    cols = ["Company", "Country", f"Mkt cap ({result.currency}m)", f"EV ({result.currency}m)"]
    df = pd.DataFrame(rows, columns=cols + [MULT_LABELS[s.key] for s in specs], index=index)
    df.index.name = "Ticker"
    return df


def multiples_css(result: CompsResult, df: pd.DataFrame) -> pd.DataFrame:
    """Cell CSS for multiples_frame: NM grey italic, outliers amber, target green / red vs the peer median."""
    css = pd.DataFrame("", index=df.index, columns=df.columns)
    specs = visible_specs(result)       # same columns as multiples_frame
    for idx in df.index:
        for col in (MULT_LABELS[s.key] for s in specs):
            if str(df.at[idx, col]).startswith(NM):
                css.at[idx, col] = NM_CSS
    for cc in result.peers:
        for s in specs:
            if cc.multiples[s.key].outlier or cc.multiples[s.key].excluded:
                css.at[cc.ticker, MULT_LABELS[s.key]] = OUTLIER_CSS
    if result.target:
        t_idx = f"{result.target.ticker} (target)"
        for s in specs:
            m, med = result.target.multiples[s.key], result.stats[s.key].median
            if m.value is None or med is None or m.value == med:
                continue
            css.at[t_idx, MULT_LABELS[s.key]] = DISCOUNT_CSS if m.value < med else PREMIUM_CSS
        for s in specs:
            p = premium_to_median(result, s.key)
            if p:
                css.at[PREMIUM_LABEL, MULT_LABELS[s.key]] = DISCOUNT_FILL_CSS if p < 0 else PREMIUM_FILL_CSS
    return css


def cell_notes(result: CompsResult) -> dict[tuple[str, str], str]:
    """Hover text for every multiple cell that is an outlier or left out of the statistics.

    Key = (row label as in multiples_frame, column label). Only multiples that are shown.
    """
    notes: dict[tuple[str, str], str] = {}
    for cc in _companies(result):
        row = f"{cc.ticker} (target)" if cc is result.target else cc.ticker
        for s in visible_specs(result):
            m = cc.multiples[s.key]
            if m.value is None:
                continue
            parts = []
            if m.outlier:
                # The cap is the one compute_multiple used: the config cap of the multiple's family.
                cap = result.config.outlier_caps.get(s.family)
                capped = f" {cap:.1f}x" if cap is not None else ""
                parts.append(f"above the{capped} outlier cap")
            if m.excluded:
                parts.append(m.excluded)
            if parts:
                left_out = m.excluded or result.config.exclude_outliers_from_stats
                text = "; ".join(parts)
                notes[(row, MULT_LABELS[s.key])] = ("Left out of the statistics: " + text if left_out
                                                    else text[0].upper() + text[1:])
    return notes


def implied_css(df: pd.DataFrame) -> pd.DataFrame:
    """Cell CSS for implied_frame: NM grey italic, upside green / downside red."""
    css = pd.DataFrame("", index=df.index, columns=df.columns)
    for idx in df.index:
        for col in df.columns:
            v = str(df.at[idx, col])
            if v.startswith(NM) or v == "n/a":
                css.at[idx, col] = NM_CSS
            elif col.startswith("Upside"):
                css.at[idx, col] = PREMIUM_CSS if v.startswith("-") else DISCOUNT_CSS
    return css


def ev_bridge_frame(result: CompsResult) -> pd.DataFrame:
    """Market cap + debt + preferred + minority interest - cash = EV, every component (reporting ccy, m)."""
    rows, index = [], []
    for cc in list(result.peers) + ([result.target] if result.target else []):
        c, b = cc.company, cc.bridge
        fx = c.fx
        rows.append([
            c.name or c.ticker,
            fx.original_financial_currency if fx else c.financial_currency,
            f"{fx.rate_financials:.4f}" if fx else "1.0000",
            fmt_m(b.market_cap), fmt_m(b.total_debt), fmt_m(b.lease_liabilities), fmt_m(b.preferred_equity),
            fmt_m(b.minority_interest), fmt_m(b.cash), fmt_m(b.enterprise_value),
            c.data_date.isoformat(), c.fiscal_year_end or "n/a",
        ])
        index.append(cc.ticker + (" (target)" if cc is result.target else ""))
    ccy = result.currency
    cols = ["Company", "Orig. ccy", f"FX to {ccy}", "Market cap", "+ Total debt", "  of which leases",
            "+ Preferred", "+ Minority int.", "- Cash", "= EV", "Data date", "FYE"]
    df = pd.DataFrame(rows, columns=cols, index=index)
    df.index.name = "Ticker"
    return df


def implied_frame(result: CompsResult) -> pd.DataFrame:
    """Target's implied share price at the peers' 25th percentile / median / 75th percentile multiples."""
    t = result.target
    if t is None:
        return pd.DataFrame()
    c = t.company
    local = c.fx.original_price_currency if c.fx else c.price_currency
    current = c.price / c.fx.rate_price if c.fx and c.fx.rate_price else c.price
    rows = []
    shown = {s.key for s in visible_specs(result)}      # rows of hidden (all-NM) multiples are dropped
    for key, iv in result.implied.items():
        if key not in shown:
            continue
        spec = SPECS_BY_KEY[key]
        st = result.stats[key]
        if iv.mid is None:
            rows.append([spec.label, fmt_m(iv.metric_value), fmt_x(st.p25), fmt_x(st.median), fmt_x(st.p75),
                         NM, NM, NM, fmt_price(current), f"NM ({iv.nm_reason})"])
            continue
        mid_local = iv.mid.share_price_local
        upside = (mid_local / current - 1) if mid_local is not None and current else None
        rows.append([spec.label, fmt_m(iv.metric_value), fmt_x(iv.low.multiple), fmt_x(iv.mid.multiple),
                     fmt_x(iv.high.multiple), fmt_price(iv.low.share_price_local),
                     fmt_price(iv.mid.share_price_local), fmt_price(iv.high.share_price_local),
                     fmt_price(current), fmt_pct(upside)])
    cols = ["Multiple", f"Target metric ({result.currency}m)", "25th pct", "Median", "75th pct",
            f"Price @ 25th ({local})", f"Price @ median ({local})", f"Price @ 75th ({local})",
            f"Current price ({local})", "Upside / (downside) @ median"]
    return pd.DataFrame(rows, columns=cols).set_index("Multiple")


def flags_list(result: CompsResult, failures: dict[str, str] | None = None) -> list[str]:
    """Per-company data flags and dropped peers, for footnotes."""
    out = [f"{cc.ticker}: {f}" for cc in list(result.peers) + ([result.target] if result.target else [])
           for f in cc.flags]
    out += [f"{t}: dropped ({why})" for t, why in (failures or {}).items()]
    return out


# ----------------------------------------------------------------------------------- shareable links

LINK_DEFAULTS = {"ticker": None, "n_peers": 10, "band": (0.1, 10.0), "region": "Global", "currency": "USD",
                 "leases": True, "build": False, "set": "default"}


def parse_link(query: dict, regions: tuple[str, ...], currencies: list[str]) -> dict:
    """URL query (?ticker=RACE.MI&peers=8&band=0.2,5&region=Europe&ccy=EUR&leases=0&build=1) -> settings.

    Anything missing or invalid falls back to the default, so a bad link never breaks the app.
    """
    def first(key):
        v = query.get(key)
        return v[0] if isinstance(v, list) else v

    out = dict(LINK_DEFAULTS)
    tickers = parse_tickers(first("ticker"))
    out["ticker"] = tickers[0] if tickers else None
    try:
        out["n_peers"] = min(max(int(first("peers")), 3), 25)
    except (TypeError, ValueError):
        pass
    try:
        lo, hi = (float(x) for x in str(first("band")).split(","))
        if 0.05 <= lo < 1 < hi <= 20:
            out["band"] = (lo, hi)
    except (TypeError, ValueError):
        pass
    region = first("region")
    match = [r for r in regions if region and r.lower() == str(region).lower()]
    if match:
        out["region"] = match[0]
    ccy = str(first("ccy") or "").upper()
    if ccy in currencies:
        out["currency"] = ccy
    out["leases"] = str(first("leases") or "1") not in ("0", "false", "no")
    out["build"] = str(first("build") or "0") in ("1", "true", "yes")
    # Any non-empty value is kept, so the app can say the set is not available instead of dropping it
    # silently (whether it exists for THIS company is only known after the screen). The text is cleaned
    # first because the app echoes it in a message: lower case, only a-z 0-9 _ - survive (every other
    # character becomes "-", so no markup, link or quote gets through), and at most 20 characters.
    peer_set = re.sub(r"[^a-z0-9_-]", "-", str(first("set") or "").strip().lower())[:20]
    if peer_set:
        out["set"] = peer_set
    return out


def link_query(ticker: str, n_peers: int, band: tuple[float, float], region: str, currency: str,
               leases: bool, build: bool, peer_set: str = "default") -> dict[str, str]:
    """Inverse of parse_link: the query string that reproduces the current view."""
    q = {"ticker": ticker, "peers": str(n_peers), "band": f"{band[0]:g},{band[1]:g}", "region": region,
         "ccy": currency}
    if not leases:
        q["leases"] = "0"
    if build:
        q["build"] = "1"
    if peer_set not in ("default", ""):
        q["set"] = peer_set
    return q


# ----------------------------------------------------------------------------------- peer sets and comparability
# One wording for the app and the CLI.

CUSTOM_SET_LABEL = "custom list (edited)"


def set_label(option: PeerSetOption | None, selection: PeerSelection | None = None) -> str:
    """Name of a peer set as the user sees it. The automatic list is "Auto-selected", or the curated
    label when the screen was run with a curated set; None = a list the user edited by hand."""
    if option is None:
        return CUSTOM_SET_LABEL
    if option.key == "auto":
        cur = selection.curated if selection is not None else None
        return f"{cur.label} (curated)" if cur else AUTO_SET_LABEL
    return option.label


def set_choices(alternatives, curated_label: str | None = None) -> dict[str, str]:
    """Control labels -> peer-set keys, in display order: Auto-selected, the alternatives, then the curated set."""
    out = {AUTO_SET_LABEL: "auto", **{o.label: o.key for o in alternatives}}
    if curated_label:
        out[curated_label] = "curated"
    return out


def screen_fit_text(selection: PeerSelection, tickers: list[str] | tuple[str, ...]) -> str:
    """One line before building: do these peers have the target's margins and growth? (screening data)"""
    cands = selection.candidates
    frame = cands.loc[[t for t in tickers if t in cands.index]]
    t = selection.target.screening
    check = assess_screen(t.ebitda_margin, t.revenue_growth, frame)
    # Peers the user added by hand although they are not independent of the target (D-065): said in
    # a sentence of its own, because it is not about margins or growth.
    related = [f"{k} ({v})" for k, v in getattr(selection, "related", {}).items() if k in frame.index]
    own = f" Not independent of the target: {'; '.join(related)}." if related else ""
    if check.level == OK:
        note = f" (not measurable: {'; '.join(check.unmeasured)})" if check.unmeasured else ""
        return f"Margins and growth: in line with the target{note}.{own}"
    why = "; ".join(f.text for f in check.reasons)
    return f"Margins and growth: {check.headline}" + (f" {why}." if why else "") + own


def option_frame(option: PeerSetOption) -> pd.DataFrame:
    """The peers of a set in display order, for the CLI: size, margin, growth and the set's rule value."""
    f = option.frame
    out = pd.DataFrame({
        "Company": f["name"].astype(str).str.slice(0, 28),
        "Country": f["country"].astype(str).str.slice(0, 14),
        "Industry": f["industry"].astype(str).str.slice(0, 26),
        "Mkt cap ($bn)": (f["market_cap_usd"] / 1e9).map(lambda v: f"{v:,.1f}"),
        "Size": f["size_x"].map(lambda v: f"{v:.2f}x"),
        "Growth": f["revenue_growth"].map(fmt_pct),
        "Margin": f["ebitda_margin"].map(fmt_pct),
        option.value_label: f["rule_value"].map(lambda v: "n/a" if _missing(v) else f"{v:.2f}"),
    })
    out.index.name = "Ticker"
    return out


def sets_text(selection: PeerSelection, auto: PeerSetOption, alternatives, curated_label: str | None = None) -> str:
    """The peer sets available for this company, each with its CLI flag and one-line description."""
    rows = [("auto", set_label(auto, selection), auto.how)]
    rows += [(o.key, o.label, o.how) for o in alternatives]
    lines = ["PEER SETS AVAILABLE (choose one with --peer-set)"]
    for key, label, how in rows:
        lines.append(f"  --peer-set {key:<9} {label}: {how}")
    if curated_label:
        lines.append(f"  --peer-set {'curated':<9} {curated_label} (curated): a hand-picked set, see peers_overrides.yaml")
    if not alternatives:
        lines.append("  (no alternative set differs enough from the automatic list for this company)")
    return "\n".join(lines)


def other_sets_lines(run: CompsRun) -> list[str]:
    return [f"--peer-set {key}  ({label})" for key, label in run.other_sets]


def comparability_text(check: ComparabilityCheck, other_sets: list[str] | tuple[str, ...] = ()) -> str:
    """CLI block: LEVEL IN CAPITALS, the reasons, and the other peer sets with the exact flag to use."""
    head = f"COMPARABILITY: {check.level.upper()}"
    if check.level == OK:
        return f"{head}\n  {check.headline}"
    lines = [head] + ["  " + ln for ln in check.message(alternatives=()).splitlines()]
    if other_sets:
        lines.append("  Other peer sets to try: " + "; ".join(other_sets))
    return "\n".join(lines)


# ----------------------------------------------------------------------------------- peer-implied target price
# Display only: every number comes from comps.calc.target_price, nothing is recalculated here.

TARGET_PRICE_LAST_LINE = ("This is the price at which the target would trade on its peers' multiples. "
                          "Educational, not investment advice.")


def target_price_frame(tp: TargetPrice) -> pd.DataFrame:
    """One row per multiple: the ones used in the blend first, then those left out, each in spec order."""
    ccy = tp.currency
    order = {s.key: i for i, s in enumerate(MULTIPLE_SPECS)}
    rows, index = [], []
    for line in sorted(tp.used, key=lambda x: order[x.key]):
        rows.append([f"{line.weight:.0%}", fmt_price(line.low), fmt_price(line.mid), fmt_price(line.high), "used"])
        index.append(line.label)
    for lo in sorted(tp.left_out, key=lambda x: order[x.key]):
        rows.append(["–", "–", "–", "–", f"left out: {lo.reason}"])
        index.append(lo.label)
    df = pd.DataFrame(rows, columns=["Weight", f"Low ({ccy})", f"Mid ({ccy})", f"High ({ccy})", "Status"],
                      index=index)
    df.index.name = "Multiple"
    return df


def target_price_text(tp: TargetPrice, check: ComparabilityCheck | None = None) -> str:
    """The CLI block for the peer-implied target price (a statement about the peers, not a forecast)."""
    lines = ["TARGET PRICE (peer-implied; not a forecast or a recommendation)"]
    left = "; ".join(f"{lo.label} ({lo.reason})" for lo in tp.left_out) or "none"
    if tp.valid:
        if tp.upside is None:
            vs = f"(current {fmt_price(tp.current)})"
        else:
            # Same sign convention as the rest of the tool: a negative percentage is in brackets.
            word = "downside" if tp.upside < 0 else "upside"
            vs = f"(current {fmt_price(tp.current)}, {word} {fmt_premium(tp.upside)})"
        lines.append(f"  Peer-implied price: {fmt_price(tp.mid)} {tp.currency}   {vs}")
        lines.append(f"  Range: low {fmt_price(tp.low)} / mid {fmt_price(tp.mid)} / high {fmt_price(tp.high)}"
                     f"   (peers' 25th percentile / median / 75th percentile multiples)")
        lines.append(f"  Weights: {tp.weights_text()}")
    else:
        lines.append(f"  Peer-implied price: {NM} (no multiple gives a valid price)")
    lines.append(f"  Left out: {left}")
    if check is not None and check.level in ("caution", "poor"):
        lines.append(f"  Comparability: {check.level.upper()}. {check.headline}")
    lines.append("  " + TARGET_PRICE_LAST_LINE)
    return "\n".join(lines)


def cross_check_text(result: CompsResult) -> str | None:
    """One line tying the target price to the median-based figure the comparability check uses."""
    try:
        s = result.sanity
        central, gap = float(s.central_price), float(s.gap)
    except (TypeError, ValueError, ZeroDivisionError, AttributeError):
        return None
    if not (math.isfinite(central) and math.isfinite(gap)):
        return None
    return (f"Cross-check used by the comparability check: median across all multiples of the price at the "
            f"peer median = {central:,.2f} ({gap:+.0%} vs market). It is not the target price: that one is a "
            f"weighted average over the multiples listed as used.")


def banner_markdown(check: ComparabilityCheck) -> str:
    """The same message for the app: blank lines between the parts so Markdown keeps them apart."""
    return check.message().replace("\n", "\n\n")


# ----------------------------------------------------------------------------------- stored summary

def summary_dict(result: CompsResult, tp, as_of: str, check: ComparabilityCheck | None = None) -> dict:
    """The headline numbers of one comps run as plain JSON-ready data (for the landing-page preview).

    Written next to each workbook by the daily refresh (``cli.py --summary-json``) and read back by the
    app, so the preview shows numbers that were actually computed, with their date. Nothing new is
    calculated: EV / LTM EBITDA of every company and its statistics come from ``result``, the
    peer-implied price from ``tp`` (comps.calc.target_price.TargetPrice).
    """
    from comps.peers.universe import normalize_name

    key = "ev_ebitda_ltm"
    st = result.stats[key]
    t = result.target
    name = (t.company.name or t.ticker) if t else ""
    short = normalize_name(name).title() or (t.ticker if t else "")
    return {
        "ticker": t.ticker if t else None, "name": name, "short_name": short, "as_of": as_of,
        "currency": result.currency, "n_peers": st.n,
        "median_ev_ebitda": st.median, "p25_ev_ebitda": st.p25, "p75_ev_ebitda": st.p75,
        "target_ev_ebitda": t.multiples[key].value if t else None,
        "premium": premium_to_median(result, key),
        "peers": [{"ticker": cc.ticker, "ev_ebitda": cc.multiples[key].value,
                   "in_stats": cc.multiples[key].in_stats} for cc in result.peers],
        "target_price": {"currency": tp.currency, "current": tp.current, "low": tp.low, "mid": tp.mid,
                         "high": tp.high, "upside": tp.upside, "weights": tp.weights_text()},
        "comparability": check.level if check is not None else None,
    }
