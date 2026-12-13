"""Bank-formatted Excel comps table with LIVE formulas.

Workbook
  * Comps           - the comps table (all formulas, black) + assumption levers (blue)
  * Inputs          - every hardcoded number in ORIGINAL currency, millions (blue)
  * Peer Selection  - why each peer was picked: funnel and score breakdown

Live chain:  Inputs (blue)  ->  FX conversion  ->  market cap & EV build-up  ->  multiples
             ->  statistics basis (excl. NM / outliers)  ->  Max..Min  ->  implied valuation
Change any blue cell (a share price, a debt figure, the lease switch, an outlier cap) and the
whole table recalculates.

IB conventions: blue font = hardcoded input, black = formula; USD millions with 1 decimal;
multiples 0.0x; "NM" for not meaningful; target shown separately below the peers; implied
valuation from the 25th-75th percentile multiples; footnotes with sources and definitions.

Run ``python -m comps.output.excel RACE.MI`` to build ./output/RACE.MI_comps_<date>.xlsx.
"""

from __future__ import annotations

import argparse
import io
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties
from openpyxl.worksheet.worksheet import Worksheet

from comps.calc.multiples import MULTIPLE_SPECS, CompanyComps, CompsResult
from comps.data.cache import PROJECT_ROOT
from comps.peers.select import PeerSelection

OUTPUT_DIR = PROJECT_ROOT / "output"

# --------------------------------------------------------------------------------------------
# Styles
# --------------------------------------------------------------------------------------------

FONT_NAME = "Arial"
BLUE = "0000FF"
NAVY = "1F3864"
GREY = "808080"

F_BASE = Font(name=FONT_NAME, size=10)
F_INPUT = Font(name=FONT_NAME, size=10, color=BLUE)
F_BOLD = Font(name=FONT_NAME, size=10, bold=True)
F_TITLE = Font(name=FONT_NAME, size=14, bold=True, color=NAVY)
F_SUB = Font(name=FONT_NAME, size=10, italic=True, color=GREY)
F_HEAD = Font(name=FONT_NAME, size=10, bold=True, color="FFFFFF")
F_SECTION = Font(name=FONT_NAME, size=11, bold=True, color=NAVY)
F_HELPER = Font(name=FONT_NAME, size=9, italic=True, color=GREY)
F_NOTE = Font(name=FONT_NAME, size=8, color="404040")

FILL_HEAD = PatternFill("solid", fgColor=NAVY)
FILL_TARGET = PatternFill("solid", fgColor="DDEBF7")
FILL_STATS = PatternFill("solid", fgColor="F2F2F2")
FILL_OUTLIER = PatternFill("solid", fgColor="FCE4D6")
FILL_LEVER = PatternFill("solid", fgColor="FFFF00")

THIN = Side(style="thin", color="808080")
B_TOP = Border(top=THIN)
B_BOTTOM = Border(bottom=THIN)

NUM_M = '#,##0.0_);(#,##0.0);"–"_)'          # millions, 1 decimal, zero as dash
NUM_PRICE = '#,##0.00_);(#,##0.00);"–"_)'
NUM_MULT = '0.0"x"_);(0.0"x");"–"_)'
NUM_PCT = '0.0%_);(0.0%);"–"_)'
NUM_FX = '0.0000'
NUM_INT = '0'

RIGHT = Alignment(horizontal="right")
CENTER_WRAP = Alignment(horizontal="center", vertical="center", wrap_text=True)

# --------------------------------------------------------------------------------------------
# Layout constants
# --------------------------------------------------------------------------------------------

# Inputs sheet columns (original currency, millions except price / FX)
IN_COLS = [
    ("ticker", "Ticker", 12), ("name", "Company", 32), ("role", "Role", 8), ("country", "Country", 14),
    ("price_ccy", "Price ccy", 8), ("price", "Share price (price ccy)", 12),
    ("fx_price", "FX price ccy → reporting", 12), ("shares", "Shares (m, basic)", 12),
    ("fin_ccy", "Financials ccy", 9), ("fx_fin", "FX fin. ccy → reporting", 12),
    ("debt", "Total debt incl. leases (m)", 13), ("leases", "o/w lease liabilities (m)", 12),
    ("pref", "Preferred equity (m)", 11), ("mi", "Minority interest (m)", 11),
    ("cash", "Cash & ST investments (m)", 12),
    ("rev_ltm", "Revenue LTM (m)", 12), ("ebitda_ltm", "EBITDA LTM (m)", 12),
    ("ebit_ltm", "EBIT LTM (m)", 12), ("ni_ltm", "Net income LTM (m)", 12),
    ("est_ccy", "Estimates ccy", 9), ("fx_est", "FX est. ccy → reporting", 12),
    ("rev_ntm", "Revenue NTM (m)", 12), ("ebitda_ntm", "EBITDA NTM (m)", 12),
    ("ebit_ntm", "EBIT NTM (m)", 12), ("ni_ntm", "Net income NTM (m)", 12),
    ("fye", "Fiscal year end", 11), ("ltm_end", "LTM period end", 11), ("bs_date", "Balance sheet date", 11),
    ("price_date", "Price date", 11), ("ltm_basis", "LTM basis", 34), ("ntm_basis", "NTM basis", 44),
]
IN = {key: get_column_letter(i + 1) for i, (key, _, _) in enumerate(IN_COLS)}
IN_HEADER_ROW, IN_FIRST_ROW = 4, 5

# Comps sheet: assumption levers
LEASE_CELL = "$C$5"
CAP_CELLS = {"EV/Revenue": "$C$6", "EV/EBITDA": "$C$7", "EV/EBIT": "$C$8", "P/E": "$C$9"}

# Block A (market data & EV) and block B (operating metrics) column letters
A_COLS = ["Country", "Ccy", "FX rate", "Share price", "Shares (m)", "Market cap", "+ Total debt",
          "+ Preferred", "+ Minority interest", "– Cash & ST inv.", "Enterprise value", "Notes"]
B_COLS = ["FYE", "LTM to", "Revenue LTM", "Revenue NTM", "EBITDA LTM", "EBITDA NTM", "EBIT LTM",
          "EBIT NTM", "Net income LTM", "Net income NTM", "EBITDA margin LTM"]
EV_COL, MCAP_COL, SHARES_COL = "M", "H", "G"
BRIDGE_COLS = ("I", "J", "K", "L")                       # debt, preferred, minority, cash
METRIC_COL = {  # block B column of each CompanyData metric
    "revenue_ltm": "E", "revenue_ntm": "F", "ebitda_ltm": "G", "ebitda_ntm": "H",
    "ebit_ltm": "I", "ebit_ntm": "J", "net_income_ltm": "K", "net_income_ntm": "L",
}
MULT_COLS = [get_column_letter(3 + i) for i in range(len(MULTIPLE_SPECS))]          # C..J
HELPER_COLS = [get_column_letter(12 + i) for i in range(len(MULTIPLE_SPECS))]       # L..S
STAT_ROWS = [("Max", "MAX({r})"), ("75th percentile", "PERCENTILE({r},0.75)"), ("Mean", "AVERAGE({r})"),
             ("Median", "MEDIAN({r})"), ("25th percentile", "PERCENTILE({r},0.25)"), ("Min", "MIN({r})")]


@dataclass
class _Rows:
    """Row numbers of each company in each block, so formulas can reference them."""
    inputs: dict[str, int]
    a: dict[str, int]
    b: dict[str, int]
    c: dict[str, int]
    stats: dict[str, int]
    count_row: int = 0


def _m(v: float | None) -> float | None:
    return None if v is None else v / 1e6


def _orig(value: float | None, rate: float | None) -> float | None:
    """Back out the original-currency figure from a converted one (rate = reporting per original)."""
    if value is None:
        return None
    return value / rate if rate else value


def _put(ws: Worksheet, ref: str, value, font: Font = F_BASE, fmt: str | None = None, **style):
    cell = ws[ref]
    cell.value = value
    cell.font = font
    if fmt:
        cell.number_format = fmt
    for k, v in style.items():
        setattr(cell, k, v)
    return cell


def _header_row(ws: Worksheet, row: int, labels: list[str], start_col: int = 1, height: float = 30):
    for i, label in enumerate(labels):
        _put(ws, f"{get_column_letter(start_col + i)}{row}", label, F_HEAD, fill=FILL_HEAD, alignment=CENTER_WRAP)
    ws.row_dimensions[row].height = height


# ============================================================================================
# Inputs sheet
# ============================================================================================

def _input_values(cc: CompanyComps, role: str) -> dict:
    c = cc.company
    fx = c.fx
    rp = fx.rate_price if fx else 1.0
    rf = fx.rate_financials if fx else 1.0
    re = (fx.rate_estimates if fx and fx.rate_estimates else rf) if c.estimates_currency else None
    fin = lambda v: _m(_orig(v, rf))  # noqa: E731
    est = lambda v: _m(_orig(v, re))  # noqa: E731
    return {
        "ticker": c.ticker, "name": c.name, "role": role, "country": c.country,
        "price_ccy": fx.original_price_currency if fx else c.price_currency,
        "price": _orig(c.price, rp), "fx_price": rp, "shares": c.shares_outstanding / 1e6,
        "fin_ccy": fx.original_financial_currency if fx else c.financial_currency, "fx_fin": rf,
        "debt": fin(c.total_debt), "leases": fin(c.lease_liabilities), "pref": fin(c.preferred_equity),
        "mi": fin(c.minority_interest), "cash": fin(c.cash),
        "rev_ltm": fin(c.revenue_ltm), "ebitda_ltm": fin(c.ebitda_ltm), "ebit_ltm": fin(c.ebit_ltm),
        "ni_ltm": fin(c.net_income_ltm),
        "est_ccy": (fx.original_estimates_currency if fx else c.estimates_currency) or "",
        "fx_est": re if re is not None else rf,
        "rev_ntm": est(c.revenue_ntm), "ebitda_ntm": est(c.ebitda_ntm), "ebit_ntm": est(c.ebit_ntm),
        "ni_ntm": est(c.net_income_ntm),
        "fye": c.fiscal_year_end, "ltm_end": c.ltm_period_end, "bs_date": c.balance_sheet_date,
        "price_date": c.data_date, "ltm_basis": c.ltm_basis, "ntm_basis": c.ntm_basis,
    }


NUMERIC_INPUTS = {"price": NUM_PRICE, "fx_price": NUM_FX, "shares": NUM_M, "fx_fin": NUM_FX, "fx_est": NUM_FX}
DATE_INPUTS = {"ltm_end", "bs_date", "price_date"}


def _write_inputs(ws: Worksheet, result: CompsResult, as_of: date) -> dict[str, int]:
    _put(ws, "A1", "Inputs: hardcoded data in ORIGINAL currency", F_TITLE)
    _put(ws, "A2", f"Millions unless stated (share prices per share, FX = {result.currency} per 1 unit of "
                   f"original currency). Blue = hardcoded input: edit here and the Comps sheet updates. "
                   f"Empty cell = not available. Source: Yahoo Finance via yfinance, as of {as_of:%d-%b-%Y}.",
         F_SUB)
    _header_row(ws, IN_HEADER_ROW, [label for _, label, _ in IN_COLS], height=42)
    for i, (_, _, width) in enumerate(IN_COLS):
        ws.column_dimensions[get_column_letter(i + 1)].width = width

    rows = {}
    companies = [(p, "Peer") for p in result.peers] + ([(result.target, "Target")] if result.target else [])
    for offset, (cc, role) in enumerate(companies):
        r = IN_FIRST_ROW + offset
        rows[cc.ticker] = r
        for key, val in _input_values(cc, role).items():
            ref = f"{IN[key]}{r}"
            if key in DATE_INPUTS:
                _put(ws, ref, val, F_INPUT, "dd-mmm-yy")
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                _put(ws, ref, val, F_INPUT, NUMERIC_INPUTS.get(key, NUM_M))
            else:
                _put(ws, ref, val, F_BOLD if (key == "name" and role == "Target") else F_BASE)
        if role == "Target":
            for i in range(len(IN_COLS)):
                ws[f"{get_column_letter(i + 1)}{r}"].fill = FILL_TARGET
    ws.freeze_panes = f"C{IN_FIRST_ROW}"
    return rows


# ============================================================================================
# Comps sheet
# ============================================================================================

def _ref(key: str, row: int) -> str:
    return f"Inputs!${IN[key]}${row}"


def _num_or_na(key: str, row: int, fx_key: str) -> str:
    """Converted metric, or 'n/a' if the input cell is empty."""
    return f'=IF(ISNUMBER({_ref(key, row)}),{_ref(key, row)}*{_ref(fx_key, row)},"n/a")'


def _company_label(ws: Worksheet, row: int, cc: CompanyComps, is_target: bool):
    font = F_BOLD if is_target else F_BASE
    _put(ws, f"A{row}", cc.company.name, font)
    _put(ws, f"B{row}", cc.ticker, font)
    if is_target:
        for col in range(1, 15):
            ws.cell(row=row, column=col).fill = FILL_TARGET


def _block_a_row(ws: Worksheet, row: int, ir: int, cc: CompanyComps, is_target: bool, note: str):
    _company_label(ws, row, cc, is_target)
    fx = cc.company.fx
    _put(ws, f"C{row}", cc.company.country)
    _put(ws, f"D{row}", fx.original_financial_currency if fx else cc.company.financial_currency, alignment=RIGHT)
    _put(ws, f"E{row}", f"={_ref('fx_fin', ir)}", fmt=NUM_FX)
    _put(ws, f"F{row}", f"={_ref('price', ir)}*{_ref('fx_price', ir)}", fmt=NUM_PRICE)
    _put(ws, f"G{row}", f"={_ref('shares', ir)}", fmt=NUM_M)
    _put(ws, f"H{row}", f"=F{row}*G{row}", fmt=NUM_M)
    _put(ws, f"I{row}", f"=({_ref('debt', ir)}-(1-{LEASE_CELL})*{_ref('leases', ir)})*{_ref('fx_fin', ir)}", fmt=NUM_M)
    _put(ws, f"J{row}", f"={_ref('pref', ir)}*{_ref('fx_fin', ir)}", fmt=NUM_M)
    _put(ws, f"K{row}", f"={_ref('mi', ir)}*{_ref('fx_fin', ir)}", fmt=NUM_M)
    _put(ws, f"L{row}", f"={_ref('cash', ir)}*{_ref('fx_fin', ir)}", fmt=NUM_M)
    _put(ws, f"M{row}", f"=H{row}+I{row}+J{row}+K{row}-L{row}", F_BOLD if is_target else F_BASE, NUM_M)
    _put(ws, f"N{row}", note, F_NOTE)


def _block_b_row(ws: Worksheet, row: int, ir: int, cc: CompanyComps, is_target: bool):
    _company_label(ws, row, cc, is_target)
    for col, key, fmt in (("C", "fye", None), ("D", "ltm_end", "mmm-yy")):
        _put(ws, f"{col}{row}", f'=IF({_ref(key, ir)}="","n/a",{_ref(key, ir)})', fmt=fmt, alignment=RIGHT)
    for metric, col in METRIC_COL.items():
        key = {"revenue": "rev", "ebitda": "ebitda", "ebit": "ebit", "net_income": "ni"}[metric.rsplit("_", 1)[0]]
        period = metric.rsplit("_", 1)[1]
        fx_key = "fx_fin" if period == "ltm" else "fx_est"
        _put(ws, f"{col}{row}", _num_or_na(f"{key}_{period}", ir, fx_key), fmt=NUM_M, alignment=RIGHT)
    _put(ws, f"M{row}", f'=IF(AND(ISNUMBER(E{row}),ISNUMBER(G{row})),IF(E{row}>0,G{row}/E{row},"n/a"),"n/a")',
         fmt=NUM_PCT, alignment=RIGHT)


def _multiple_formula(num: str, den: str) -> str:
    """NM unless both are numbers and both are positive (D-026)."""
    return f'=IF(AND(ISNUMBER({num}),ISNUMBER({den})),IF(AND({num}>0,{den}>0),{num}/{den},"NM"),"NM")'


def _block_c_row(ws: Worksheet, row: int, ar: int, br: int, cc: CompanyComps, is_target: bool, helper: bool):
    _company_label(ws, row, cc, is_target)
    for spec, col, hcol in zip(MULTIPLE_SPECS, MULT_COLS, HELPER_COLS):
        num = f"${EV_COL}${ar}" if spec.numerator == "ev" else f"${MCAP_COL}${ar}"
        den = f"${METRIC_COL[spec.metric]}${br}"
        _put(ws, f"{col}{row}", _multiple_formula(num, den), F_BOLD if is_target else F_BASE, NUM_MULT,
             alignment=RIGHT)
        if helper:
            cap = CAP_CELLS[spec.family]
            _put(ws, f"{hcol}{row}", f'=IF(ISNUMBER({col}{row}),IF({col}{row}<={cap},{col}{row},""),"")',
                 F_HELPER, NUM_MULT, alignment=RIGHT)


def _section(ws: Worksheet, row: int, title: str):
    _put(ws, f"A{row}", title, F_SECTION)
    for col in range(1, 15):
        ws.cell(row=row, column=col).border = B_BOTTOM


def _notes_for(result: CompsResult) -> tuple[dict[str, str], list[str]]:
    """Footnote letter per company with flags, and the footnote lines."""
    letters, lines = {}, []
    everyone = list(result.peers) + ([result.target] if result.target else [])
    for cc in everyone:
        if not cc.flags:
            continue
        letter = chr(ord("a") + len(letters)) if len(letters) < 26 else f"z{len(letters)}"
        letters[cc.ticker] = f"({letter})"
        lines.append(f"({letter}) {cc.company.name}: " + "; ".join(cc.flags) + ".")
    return letters, lines


def _write_comps(ws: Worksheet, result: CompsResult, in_rows: dict[str, int], selection: PeerSelection | None,
                 as_of: date, fx_date: date, failures: dict[str, str]) -> _Rows:
    t = result.target
    ccy = result.currency
    peers = list(result.peers)
    title = f"{t.company.name} ({t.ticker})" if t else "Peer group"

    # ---- Header -----------------------------------------------------------------------------
    _put(ws, "A1", f"{title}: Trading Comparables Analysis", F_TITLE)
    _put(ws, "A2", f"{ccy} in millions, except per-share data and multiples  |  Valuation date: {as_of:%d-%b-%Y}"
                   f"  |  FX: spot rates as of {fx_date:%d-%b-%Y}", F_SUB)
    if selection is not None:
        cfg = selection.config
        cand = selection.candidates
        manual = [p.ticker for p in peers if p.ticker in cand.index and bool(cand.loc[p.ticker, "manual"])]
        n_auto = len(peers) - len(manual)
        lv = " → ".join(f["tier"] for f in selection.funnel)
        parts = []
        if n_auto:
            parts.append(f"{n_auto} auto-selected ({lv}: {selection.target.industry}; size band "
                         f"{cfg.size_band[0]}x–{cfg.size_band[1]}x market cap; region {cfg.region})")
        if manual:
            parts.append(f"{len(manual)} added manually ({', '.join(manual)})")
        _put(ws, "A3", "Peers: " + " + ".join(parts) + ". Similarity scores on the 'Peer Selection' sheet.", F_SUB)

    # ---- Assumption levers (blue) -----------------------------------------------------------
    _put(ws, "A5", "Include lease liabilities in debt (1 = yes, 0 = no)", F_BOLD)
    _put(ws, "C5", 1 if result.config.include_leases else 0, F_INPUT, NUM_INT, fill=FILL_LEVER)
    for i, (family, cell) in enumerate(CAP_CELLS.items()):
        r = 6 + i
        _put(ws, f"A{r}", f"Outlier cap: {family} (above = shaded and excluded from statistics)")
        _put(ws, cell.replace("$", ""), result.config.outlier_caps.get(family, 1e9), F_INPUT, NUM_MULT,
             fill=FILL_LEVER)
    _put(ws, "E5", "Legend:", F_BOLD)
    _put(ws, "F5", "Blue = hardcoded input (levers here, data on 'Inputs')", F_INPUT)
    _put(ws, "F6", "Black = formula")
    _put(ws, "F7", "Shaded orange = outlier above cap, excluded from statistics")
    _put(ws, "F8", "NM = not meaningful (negative / zero / missing denominator, or negative value)")
    _put(ws, "F9", "Yellow fill = assumption you can change")
    ws["F9"].fill = FILL_LEVER

    letters, note_lines = _notes_for(result)

    # ---- Block A: market data & EV ----------------------------------------------------------
    row = 11
    _section(ws, row, "Market Data & Enterprise Value Build-up")
    row += 1
    _header_row(ws, row, ["Company", "Ticker"] + A_COLS[:2] + [f"FX rate ({ccy} per unit)",
                f"Share price ({ccy})"] + A_COLS[4:], height=42)
    a_rows: dict[str, int] = {}
    row += 1
    for cc in peers:
        _block_a_row(ws, row, in_rows[cc.ticker], cc, False, letters.get(cc.ticker, ""))
        a_rows[cc.ticker] = row
        row += 1
    if t:
        row += 1
        _block_a_row(ws, row, in_rows[t.ticker], t, True, letters.get(t.ticker, ""))
        a_rows[t.ticker] = row
        row += 1

    # ---- Block B: operating metrics -------------------------------------------------------------
    row += 2
    _section(ws, row, "Operating Metrics")
    row += 1
    _header_row(ws, row, ["Company", "Ticker"] + B_COLS, height=30)
    b_rows: dict[str, int] = {}
    row += 1
    for cc in peers:
        _block_b_row(ws, row, in_rows[cc.ticker], cc, False)
        b_rows[cc.ticker] = row
        row += 1
    if t:
        row += 1
        _block_b_row(ws, row, in_rows[t.ticker], t, True)
        b_rows[t.ticker] = row
        row += 1

    # ---- Block C: multiples + statistics ----------------------------------------------------------
    row += 2
    _section(ws, row, "Valuation Multiples")
    _put(ws, f"{HELPER_COLS[0]}{row}", "Statistics basis: multiples used in the summary rows "
                                       "(NM and outliers above cap removed)", F_HELPER)
    row += 1
    _header_row(ws, row, ["Company", "Ticker"] + [s.label for s in MULTIPLE_SPECS], height=30)
    for spec, hcol in zip(MULTIPLE_SPECS, HELPER_COLS):
        _put(ws, f"{hcol}{row}", spec.label, F_HELPER, alignment=CENTER_WRAP)
    c_rows: dict[str, int] = {}
    row += 1
    first_peer = row
    for cc in peers:
        _block_c_row(ws, row, a_rows[cc.ticker], b_rows[cc.ticker], cc, False, helper=True)
        c_rows[cc.ticker] = row
        row += 1
    last_peer = row - 1

    # outlier shading (live: follows the cap cells)
    for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
        rng = f"{col}{first_peer}:{col}{last_peer}"
        cap = CAP_CELLS[spec.family]
        ws.conditional_formatting.add(
            rng, FormulaRule(formula=[f"AND(ISNUMBER({col}{first_peer}),{col}{first_peer}>{cap})"], fill=FILL_OUTLIER)
        )

    stats_rows: dict[str, int] = {}
    for label, template in STAT_ROWS:
        _put(ws, f"A{row}", label, F_BOLD, fill=FILL_STATS, border=B_TOP if label == "Max" else Border())
        ws[f"B{row}"].fill = FILL_STATS
        for col, hcol in zip(MULT_COLS, HELPER_COLS):
            r = f"{hcol}${first_peer}:{hcol}${last_peer}"
            _put(ws, f"{col}{row}", f'=IF(COUNT({r})=0,"NM",{template.format(r=r)})', F_BOLD, NUM_MULT,
                 alignment=RIGHT, fill=FILL_STATS, border=B_TOP if label == "Max" else Border())
        stats_rows[label] = row
        row += 1
    _put(ws, f"A{row}", "Number of peers in statistics", F_HELPER)
    for col, hcol in zip(MULT_COLS, HELPER_COLS):
        _put(ws, f"{col}{row}", f"=COUNT({hcol}${first_peer}:{hcol}${last_peer})", F_HELPER, NUM_INT, alignment=RIGHT)
    count_row = row
    row += 1
    if t:
        row += 1
        _block_c_row(ws, row, a_rows[t.ticker], b_rows[t.ticker], t, True, helper=False)
        c_rows[t.ticker] = row
        _put(ws, f"{HELPER_COLS[0]}{row}", "Target excluded from statistics", F_HELPER)
        row += 1

    # ---- Block D: implied valuation ---------------------------------------------------------------
    if t:
        row += 2
        tr_a, tr_b, ir = a_rows[t.ticker], b_rows[t.ticker], in_rows[t.ticker]
        local = t.company.fx.original_price_currency if t.company.fx else t.company.price_currency
        _section(ws, row, f"Implied Valuation of {t.company.name}: 25th–75th Percentile of Peer Multiples")
        row += 1
        _header_row(ws, row, [
            "Multiple", f"{t.company.name.split()[0]} metric ({ccy} m)", "25th pct", "Median", "75th pct",
            "Implied EV @ 25th", "Implied EV @ median", "Implied EV @ 75th",
            f"Price @ 25th ({local})", f"Price @ median ({local})", f"Price @ 75th ({local})",
            f"Current price ({local})", "Upside / (downside) @ median",
        ], height=42)
        row += 1
        bridge = f"($I${tr_a}+$J${tr_a}+$K${tr_a}-$L${tr_a})"
        shares = f"${SHARES_COL}${tr_a}"
        fx_price = _ref("fx_price", ir)
        for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
            _put(ws, f"A{row}", spec.label, F_BOLD)
            _put(ws, f"B{row}", f"=${METRIC_COL[spec.metric]}${tr_b}", fmt=NUM_M, alignment=RIGHT)
            for src_label, dst in (("25th percentile", "C"), ("Median", "D"), ("75th percentile", "E")):
                _put(ws, f"{dst}{row}", f"={col}${stats_rows[src_label]}", fmt=NUM_MULT, alignment=RIGHT)
            for mcol, evcol, pcol in (("C", "F", "I"), ("D", "G", "J"), ("E", "H", "K")):
                plus_bridge = f"+{bridge}" if spec.numerator == "equity" else ""
                _put(ws, f"{evcol}{row}",
                     f'=IF(AND(ISNUMBER({mcol}{row}),ISNUMBER($B{row})),IF($B{row}>0,{mcol}{row}*$B{row}'
                     f'{plus_bridge},"NM"),"NM")', fmt=NUM_M, alignment=RIGHT)
                _put(ws, f"{pcol}{row}", f'=IF(ISNUMBER({evcol}{row}),({evcol}{row}-{bridge})/{shares}/{fx_price},"NM")',
                     fmt=NUM_PRICE, alignment=RIGHT)
            _put(ws, f"L{row}", f"={_ref('price', ir)}", fmt=NUM_PRICE)
            _put(ws, f"M{row}", f'=IF(ISNUMBER(J{row}),J{row}/L{row}-1,"NM")', fmt=NUM_PCT, alignment=RIGHT)
            row += 1
        _put(ws, f"A{row}", "Implied EV = peer multiple × target metric (P/E: equity value = P/E × net income, "
                            "then + net debt and other claims). Implied price = (EV – debt – preferred – minority "
                            "+ cash) ÷ shares, in the target's trading currency.", F_NOTE)
        row += 1

    # ---- Footnotes ----------------------------------------------------------------------------------
    row += 2
    _put(ws, f"A{row}", "Notes and sources", F_BOLD)
    row += 1
    general = [
        f"Source: Yahoo Finance via the unofficial yfinance library (may be incomplete or delayed), retrieved "
        f"{as_of:%d-%b-%Y}; peer universe and classification: financedatabase. Hardcoded data on the 'Inputs' sheet.",
        f"All figures converted to {ccy} at Yahoo spot closing rates as of {fx_date:%d-%b-%Y} (one date for "
        f"every company); original currency and FX rate shown per company.",
        "Enterprise value = market capitalisation + total debt (incl. lease liabilities when the switch in C5 = 1) + "
        "preferred equity + minority interest – cash & equivalents and short-term investments. Balance sheet items "
        "from the latest reported balance sheet.",
        "Market capitalisation = latest share price × basic shares outstanding (not fully diluted).",
        "LTM = sum of the last four reported quarters (latest fiscal year where 4 quarters are not available). "
        "EBIT = reported operating income; EBITDA = EBIT + D&A from the cash flow statement; net income attributable "
        "to common shareholders. Figures are as reported, not adjusted for non-recurring items.",
        "NTM = time-weighted blend of current and next fiscal year consensus mean estimates. NTM EBITDA and EBIT "
        "consensus is not available from the data source (NM). NTM net income = NTM EPS × current shares.",
        "NM = not meaningful: negative, zero or missing denominator, or negative enterprise value. Multiples above "
        "the caps in C6:C9 are shaded and excluded from the summary statistics.",
        "Summary statistics exclude the target, NM and outliers. Percentiles = PERCENTILE (inclusive, linear "
        "interpolation).",
    ]
    for i, line in enumerate(general, 1):
        _put(ws, f"A{row}", f"{i}. {line}", F_NOTE)
        row += 1
    if note_lines:
        row += 1
        _put(ws, f"A{row}", "Company-specific notes", F_BOLD)
        row += 1
        for line in note_lines:
            _put(ws, f"A{row}", line, F_NOTE)
            row += 1
    if failures:
        row += 1
        _put(ws, f"A{row}", "Peers dropped (no usable data): " + "; ".join(f"{k}: {v}" for k, v in failures.items()),
             F_NOTE)

    # ---- Sheet setup --------------------------------------------------------------------------------
    widths = {"A": 36, "B": 13, "N": 9}
    for col in range(1, 21):
        letter = get_column_letter(col)
        ws.column_dimensions[letter].width = widths.get(letter, 12.5)
    ws.freeze_panes = "C5"
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    return _Rows(in_rows, a_rows, b_rows, c_rows, stats_rows, count_row)


# ============================================================================================
# Peer Selection sheet
# ============================================================================================

def _write_selection(ws: Worksheet, sel: PeerSelection, chosen: list[str]):
    t = sel.target
    _put(ws, "A1", f"Peer Selection: {t.name} ({t.ticker})", F_TITLE)
    _put(ws, "A2", f"{t.sector} > {t.industry_group} > {t.industry}  |  market cap ${t.market_cap_usd / 1e9:,.1f}bn  |  "
                   f"size band {sel.config.size_band[0]}x–{sel.config.size_band[1]}x  |  region {sel.config.region}  |  "
                   f"screened {sel.as_of:%d-%b-%Y}. Values are model outputs pasted as hardcodes (blue).", F_SUB)
    _put(ws, "A4", "Funnel", F_SECTION)
    _header_row(ws, 5, ["Tier", "Classification", "In class", "In size buckets", "With market data",
                        "In size band (cumulative)"])
    r = 6
    for f in sel.funnel:
        for i, key in enumerate(["tier", "value", "in_classification", "in_size_buckets", "with_market_data",
                                 "cumulative_in_size_band"]):
            v = f[key]
            _put(ws, f"{get_column_letter(i + 1)}{r}", v, F_INPUT if isinstance(v, int) else F_BASE)
        r += 1
    r += 1
    _put(ws, f"A{r}", "Score: industry 40 / industry group 25 / sector 10 + size 20 + revenue growth 20 + "
                      "EBITDA margin 20 = 100. Missing data scores 0.", F_SUB)
    r += 1
    heads = ["Ticker", "Company", "Country", "Match", "Industry", "Market cap ($bn)", "Size vs target",
             "Revenue growth", "EBITDA margin", "Industry pts", "Size pts", "Growth pts", "Margin pts", "Score",
             "In comps", "Rationale / data flags"]
    _header_row(ws, r, heads, height=30)
    r += 1
    fmts = [None, None, None, None, None, NUM_PRICE, NUM_MULT, NUM_PCT, NUM_PCT, '0.0', '0.0', '0.0', '0.0', '0.0']
    for sym, row in sel.candidates.iterrows():
        vals = [sym, row["name"], row["country"], row["match"], row["industry"], row["market_cap_usd"] / 1e9,
                row["size_x"], row["revenue_growth"], row["ebitda_margin"], row["pts_industry"], row["pts_size"],
                row["pts_growth"], row["pts_margin"], row["score"]]
        for i, (v, fmt) in enumerate(zip(vals, fmts)):
            if isinstance(v, float) and v != v:  # NaN
                v = None
            num = isinstance(v, (int, float)) and not isinstance(v, bool)
            _put(ws, f"{get_column_letter(i + 1)}{r}", v, F_INPUT if num else F_BASE, fmt)
        _put(ws, f"O{r}", "Yes" if sym in chosen else "", F_BOLD)
        _put(ws, f"P{r}", row["rationale"] + (f" | FLAG: {row['flags']}" if row["flags"] else ""), F_NOTE)
        r += 1
    for col, w in zip("ABCDEFGHIJKLMNOP", [12, 30, 14, 14, 26, 11, 9, 9, 9, 8, 8, 8, 8, 8, 8, 90]):
        ws.column_dimensions[col].width = w
    ws.sheet_view.showGridLines = False


# ============================================================================================
# Public API
# ============================================================================================

def default_filename(result: CompsResult, as_of: date | None = None) -> str:
    everyone = list(result.peers) + ([result.target] if result.target else [])
    as_of = as_of or max(cc.company.data_date for cc in everyone)
    stem = result.target.ticker if result.target else "peers"
    return f"{stem}_comps_{as_of:%Y-%m-%d}.xlsx"


def build_workbook(result: CompsResult, selection: PeerSelection | None = None,
                   failures: dict[str, str] | None = None, as_of: date | None = None) -> Workbook:
    """Build the comps workbook in memory (Comps, Inputs, optional Peer Selection)."""
    everyone = list(result.peers) + ([result.target] if result.target else [])
    as_of = as_of or max(cc.company.data_date for cc in everyone)
    fx_dates = [cc.company.fx.fx_date for cc in everyone if cc.company.fx]
    fx_date = max(fx_dates) if fx_dates else as_of

    wb = Workbook()
    comps_ws = wb.active
    comps_ws.title = "Comps"
    inputs_ws = wb.create_sheet("Inputs")
    in_rows = _write_inputs(inputs_ws, result, as_of)
    _write_comps(comps_ws, result, in_rows, selection, as_of, fx_date, failures or {})
    if selection is not None:
        _write_selection(wb.create_sheet("Peer Selection"), selection, [p.ticker for p in result.peers])
    wb.calculation = CalcProperties(fullCalcOnLoad=True)   # Excel computes every formula on open
    return wb


def workbook_bytes(result: CompsResult, selection: PeerSelection | None = None,
                   failures: dict[str, str] | None = None, as_of: date | None = None) -> bytes:
    """The .xlsx file as bytes (for a download button), identical to what export_comps saves."""
    buf = io.BytesIO()
    build_workbook(result, selection, failures, as_of).save(buf)
    return buf.getvalue()


def export_comps(result: CompsResult, path: Path | str | None = None, selection: PeerSelection | None = None,
                 failures: dict[str, str] | None = None, as_of: date | None = None) -> Path:
    """Write the comps workbook and return its path."""
    path = Path(path) if path is not None else OUTPUT_DIR / default_filename(result, as_of)
    path.parent.mkdir(parents=True, exist_ok=True)
    build_workbook(result, selection, failures, as_of).save(path)
    return path


def main(argv: list[str] | None = None) -> None:
    from comps.calc.multiples import CompsConfig
    from comps.pipeline import run_comps

    p = argparse.ArgumentParser(description="Build the Excel comps table for a ticker.")
    p.add_argument("ticker")
    p.add_argument("--peers", type=int, default=10, help="number of peers (default 10)")
    p.add_argument("--currency", default="USD")
    p.add_argument("--include", nargs="*", default=[])
    p.add_argument("--exclude", nargs="*", default=[])
    p.add_argument("--exclude-leases", action="store_true")
    p.add_argument("--out", default=None, help="output path (default ./output/<TICKER>_comps_<date>.xlsx)")
    args = p.parse_args(argv)

    run = run_comps(args.ticker, max_peers=args.peers, reporting_currency=args.currency,
                    comps_config=CompsConfig(include_leases=not args.exclude_leases),
                    include=args.include, exclude=args.exclude)
    path = export_comps(run.result, args.out, run.selection, run.failures)
    print(f"Saved {path}")
    for k, v in run.failures.items():
        print(f"  dropped {k}: {v}")


if __name__ == "__main__":
    main()
