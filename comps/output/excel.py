"""Bank-formatted Excel comps workbook with LIVE formulas.

Sheets
  * Comps              - the comps table: market data, financials, multiples, peer statistics, target
  * Implied Valuation  - implied share price at the peer 25th / median / 75th multiples + football field
  * Company Data       - every hardcoded input in ORIGINAL currency (blue), assumptions (lease switch,
                         outlier caps), and the FX conversion + EV build-up (formulas)
  * Notes              - sources, definitions, FX rates, data dates, company-specific flags
  * Peer Selection     - screening funnel and similarity scores (when a selection is passed)

Live chain:  Company Data inputs (blue) -> FX -> market cap & EV build-up -> Comps multiples
             -> statistics basis (excl. NM / outliers) -> Max..Min -> Implied Valuation -> chart
Change any blue cell (a share price, a debt figure, the lease switch, an outlier cap) and every
dependent number, colour and the football field update.

Colour is meaningful only (palette shared with the web app, comps/style.py): blue = input, black =
formula; target multiples green below / red above the peer median; growth and margins green / red;
amber fill + "*" = outlier excluded from statistics; grey italic = NM / n/a.

Run ``python -m comps.output.excel RACE.MI`` to build ./output/RACE.MI_comps_<date>.xlsx.
"""

from __future__ import annotations

import argparse
import io
import math
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.chart.label import DataLabel, DataLabelList
from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.chart.series import SeriesLabel, StrRef
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.chart.text import RichText
from openpyxl.drawing.line import LineProperties
from openpyxl.drawing.text import CharacterProperties, Paragraph, ParagraphProperties
from openpyxl.formatting.rule import CellIsRule, FormulaRule, Rule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.styles.numbers import NumberFormat
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.workbook.properties import CalcProperties
from openpyxl.worksheet.worksheet import Worksheet

from comps import style as S
from comps.calc.comparability import OK, POOR, ComparabilityCheck, ComparabilityConfig, assess_comps
from comps.calc.multiples import MULTIPLE_SPECS, SPECS_BY_KEY, CompanyComps, CompsResult
from comps.calc.target_price import MIN_PEERS, TargetPrice, clean_weights, target_price
from comps.data.cache import PROJECT_ROOT
from comps.peers.alternatives import PeerSetOption
from comps.peers.select import SCORE_COMPONENTS, PeerSelection, score_method_text

OUTPUT_DIR = PROJECT_ROOT / "output"

# --------------------------------------------------------------------------------------------
# Styles
# --------------------------------------------------------------------------------------------

FONT_NAME = "Arial"
F_BASE = Font(name=FONT_NAME, size=10)
F_INPUT = Font(name=FONT_NAME, size=10, color=S.INPUT_BLUE)
F_BOLD = Font(name=FONT_NAME, size=10, bold=True)
F_TITLE = Font(name=FONT_NAME, size=14, bold=True, color=S.NAVY)
F_SUB = Font(name=FONT_NAME, size=10, color=S.NOTE_GREY)
F_HEAD = Font(name=FONT_NAME, size=10, bold=True, color=S.WHITE)
F_SECTION = Font(name=FONT_NAME, size=11, bold=True, color=S.NAVY)
F_HELPER = Font(name=FONT_NAME, size=8, italic=True, color=S.NM_GREY)
F_NOTE = Font(name=FONT_NAME, size=8, color=S.NOTE_GREY)
F_NOTE_9 = Font(name=FONT_NAME, size=9, color=S.NOTE_GREY)
F_LABEL_IT = Font(name=FONT_NAME, size=10, italic=True)

FILL_HEAD = PatternFill("solid", fgColor=S.NAVY)
FILL_TARGET = PatternFill("solid", fgColor=S.TARGET_FILL)
FILL_STATS = PatternFill("solid", fgColor=S.STATS_FILL)
FILL_OUTLIER = PatternFill("solid", fgColor=S.OUTLIER, bgColor=S.OUTLIER)
FILL_LEVER = PatternFill("solid", fgColor=S.LEVER_FILL)
FILL_DISCOUNT = PatternFill("solid", fgColor=S.POSITIVE_FILL, bgColor=S.POSITIVE_FILL)
FILL_PREMIUM = PatternFill("solid", fgColor=S.NEGATIVE_FILL, bgColor=S.NEGATIVE_FILL)

GRID = Side(style="thin", color=S.GRID)
RULE = Side(style="thin", color=S.RULE)
B_ROW = Border(bottom=GRID)
B_STATS_TOP = Border(top=RULE, bottom=GRID)
B_HEAD = Border(left=Side(style="thin", color=S.WHITE), right=Side(style="thin", color=S.WHITE))

NUM_M = '#,##0.0_);(#,##0.0);"–"_)'          # millions, 1 decimal, negatives in brackets, zero as dash
NUM_PRICE = '#,##0.00_);(#,##0.00);"–"_)'
NUM_MULT = '0.0"x"_);(0.0"x");"–"_)'
NUM_MULT_OUTLIER = '0.0"x*"_);(0.0"x*");"–"_)'
NUM_MULT_CAPTIVE = '0.0"x†"_);(0.0"x†");"–"_)'     # EV multiple left out: captive finance arm or holding structure
NUM_MULT_NTM = '0.0"x§"_);(0.0"x§");"–"_)'         # EV / NTM multiple left out: consensus on a different basis
NUM_PCT = '0.0%_);(0.0%);"–"_)'
NUM_FX = '0.0000'
NUM_INT = '0'

RIGHT = Alignment(horizontal="right", vertical="center")
LEFT = Alignment(horizontal="left", vertical="center")
CENTER = Alignment(horizontal="center", vertical="center")
CENTER_WRAP = Alignment(horizontal="center", vertical="center", wrap_text=True)

CD_SHEET, CP_SHEET, IV_SHEET, NT_SHEET, PS_SHEET = "Company Data", "Comps", "Implied Valuation", "Notes", "Peer Selection"
CD = "'Company Data'!"

# --------------------------------------------------------------------------------------------
# Company Data layout
# --------------------------------------------------------------------------------------------

LEASE_CELL = f"{CD}$C$5"
CAP_ROWS = {"EV/Revenue": 6, "EV/EBITDA": 7, "EV/EBIT": 8, "P/E": 9}
CAP_CELLS = {fam: f"{CD}$C${r}" for fam, r in CAP_ROWS.items()}
SANITY_ROW = 10
SANITY_CELL = f"{CD}$C${SANITY_ROW}"

IN_COLS = [
    ("name", "Company", 30), ("ticker", "Ticker", 11), ("role", "Role", 7),
    ("captive", "EV multiples left out: captive finance or holding structure (1 = yes)", 15),
    ("ntm_flag", "NTM consensus on a different basis (1 = yes; EV / NTM multiples left out)", 15),
    ("country", "Country", 13),
    ("price_ccy", "Price ccy", 7), ("price", "Share price (price ccy)", 11),
    ("fx_price", "FX price ccy → reporting", 11), ("shares", "Shares (m, basic, all classes)", 11),
    ("fin_ccy", "Financials ccy", 8), ("fx_fin", "FX fin. ccy → reporting", 11),
    ("debt", "Total debt incl. leases", 11), ("leases", "o/w lease liabilities", 11),
    ("pref", "Preferred equity", 10), ("mi", "Minority interest", 10),
    ("cash", "Cash & ST investments", 11),
    ("rev_ltm", "Revenue LTM", 11), ("ebitda_ltm", "EBITDA LTM", 11),
    ("ebit_ltm", "EBIT LTM", 11), ("ni_ltm", "Net income LTM", 11),
    ("est_ccy", "Estimates ccy", 8), ("fx_est", "FX est. ccy → reporting", 11),
    ("rev_ntm", "Revenue NTM", 11), ("ebitda_ntm", "EBITDA NTM", 11),
    ("ebit_ntm", "EBIT NTM", 11), ("ni_ntm", "Net income NTM", 11),
    ("fye", "Fiscal year end", 10), ("ltm_end", "LTM period end", 10), ("bs_date", "Balance sheet date", 10),
    ("price_date", "Price date", 10), ("ltm_basis", "LTM basis", 34), ("ntm_basis", "NTM basis", 44),
]
IN = {key: get_column_letter(i + 1) for i, (key, _, _) in enumerate(IN_COLS)}
IN_SECTION_ROW = 11
IN_HEADER_ROW, IN_FIRST_ROW = 12, 13

# Converted / EV build-up block on Company Data (all formulas, reporting currency)
EVB_COLS = [
    ("fin_ccy", "Fin. ccy"), ("fx", "FX rate"), ("price", "Share price"), ("shares", "Shares (m)"),
    ("mcap", "Market cap"), ("debt", "+ Total debt"), ("pref", "+ Preferred"), ("mi", "+ Minority interest"),
    ("cash", "– Cash & ST inv."), ("ev", "Enterprise value"),
    ("revenue_ltm", "Revenue LTM"), ("revenue_ntm", "Revenue NTM"), ("ebitda_ltm", "EBITDA LTM"),
    ("ebitda_ntm", "EBITDA NTM"), ("ebit_ltm", "EBIT LTM"), ("ebit_ntm", "EBIT NTM"),
    ("net_income_ltm", "Net income LTM"), ("net_income_ntm", "Net income NTM"),
]
EVB = {key: get_column_letter(3 + i) for i, (key, _) in enumerate(EVB_COLS)}     # C..T
METRIC_INPUT = {"revenue": "rev", "ebitda": "ebitda", "ebit": "ebit", "net_income": "ni"}

# --------------------------------------------------------------------------------------------
# Comps layout
# --------------------------------------------------------------------------------------------

GROUP_ROW, HEAD_ROW, FIRST_ROW = 5, 6, 7
COMPS_COLS = [
    # key, header, width, number format
    ("name", "Company", 34, None), ("ticker", "Ticker", 11, None),
    ("ccy", "Ccy", 6, None), ("price", "Share price (local)", 10, NUM_PRICE),
    ("equity", "Equity value", 11, NUM_M), ("ev", "Enterprise value", 11, NUM_M),
    ("revenue", "Revenue LTM", 11, NUM_M), ("ebitda", "EBITDA LTM", 11, NUM_M),
    ("net_income", "Net income LTM", 11, NUM_M), ("growth", "Revenue growth NTM", 10, NUM_PCT),
    ("margin", "EBITDA margin LTM", 10, NUM_PCT),
] + [(s.key, s.period, 8, NUM_MULT) for s in MULTIPLE_SPECS]
CP = {key: get_column_letter(i + 1) for i, (key, _, _, _) in enumerate(COMPS_COLS)}
MULT_COLS = [CP[s.key] for s in MULTIPLE_SPECS]                                      # L..S
LAST_COL = MULT_COLS[-1]
GROUPS = [("Market Data", "ccy", "ev"), ("Financials", "revenue", "margin"),
          ("EV / Revenue", "ev_revenue_ltm", "ev_revenue_ntm"), ("EV / EBITDA", "ev_ebitda_ltm", "ev_ebitda_ntm"),
          ("EV / EBIT", "ev_ebit_ltm", "ev_ebit_ntm"), ("P / E", "pe_ltm", "pe_ntm")]
HELPER_GAP = get_column_letter(len(COMPS_COLS) + 1)                                  # T (empty)
HELPER_COLS = [get_column_letter(len(COMPS_COLS) + 2 + i) for i in range(len(MULTIPLE_SPECS))]   # U..AB
HELPER_FLAG = get_column_letter(len(COMPS_COLS) + 2 + len(MULTIPLE_SPECS))           # AC: captive / holding flag
HELPER_NTM = get_column_letter(len(COMPS_COLS) + 3 + len(MULTIPLE_SPECS))            # AD: NTM-basis flag
STAT_ROWS = [("Max", "MAX({r})"), ("75th percentile", "PERCENTILE({r},0.75)"), ("Mean", "AVERAGE({r})"),
             ("Median", "MEDIAN({r})"), ("25th percentile", "PERCENTILE({r},0.25)"), ("Min", "MIN({r})")]
N_LABEL = "Peers in statistics"
STAT_ATTR = {"Max": "max", "75th percentile": "p75", "Mean": "mean", "Median": "median",
             "25th percentile": "p25", "Min": "min"}

# --------------------------------------------------------------------------------------------
# Implied Valuation layout
# --------------------------------------------------------------------------------------------

IV_GROUP_ROW, IV_HEAD_ROW, IV_FIRST_ROW = 4, 5, 6
IV_PRICE_COLS = {"low": "I", "mid": "J", "high": "K"}
IV_CHART_COLS = ("O", "P", "Q", "R", "S")        # label, x low, x high, y, y


@dataclass
class _Layout:
    """Where everything lives, so formulas on other sheets (and tests) can reference it."""
    cd_input: dict[str, int]       # ticker -> Company Data input row
    cd_evb: dict[str, int]         # ticker -> Company Data EV build-up row
    comps: dict[str, int]          # ticker -> Comps row
    stats: dict[str, int]          # stat label -> Comps row
    count_row: int = 0
    first_peer: int = FIRST_ROW
    last_peer: int = FIRST_ROW
    hidden: tuple[str, ...] = ()   # multiple keys hidden because every peer is NM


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


def _wrap(ws: Worksheet, first: str, last: str, row: int, text: str, font: Font = F_NOTE,
          last_row: int | None = None, horizontal: str = "left") -> None:
    """Text that wraps inside first..last (merged), with the row tall enough to show every line.

    Excel does not auto-fit the height of merged cells, so it is estimated from the column widths.
    Call after the column widths are set.
    """
    last_row = last_row or row
    if (first, row) != (last, last_row):
        ws.merge_cells(f"{first}{row}:{last}{last_row}")
    _put(ws, f"{first}{row}", text, font,
         alignment=Alignment(wrap_text=True, vertical="top", horizontal=horizontal))
    if last_row != row:
        return
    width = sum(ws.column_dimensions[get_column_letter(c)].width or 8.43
                for c in range(_col_idx(first), _col_idx(last) + 1))
    size = font.sz or 10
    per_line = max(8.0, width * 1.1 * 10 / size)
    lines = sum(max(1, math.ceil(len(part) / per_line)) for part in str(text).split("\n"))
    ws.row_dimensions[row].height = max(ws.row_dimensions[row].height or 0, lines * size * 1.3 + 3)


# ---- Column widths from the widest value each column will display (no "####" in any currency) -------------

_FIT: dict[int, dict[str, int]] = {}


def shown_length(value, fmt: str | None) -> int:
    """Characters Excel shows for value in this number format (incl. bracket / alignment padding)."""
    if value is None:
        return 0
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (date, datetime)):
        return 9                                             # dd-mmm-yy
    x = float(value)
    if fmt == NUM_PRICE:
        text = f"{abs(x):,.2f}"
    elif fmt in (NUM_MULT, NUM_MULT_OUTLIER, NUM_MULT_CAPTIVE, NUM_MULT_NTM):
        text = f"{abs(x):,.1f}x*"
    elif fmt == NUM_PCT:
        text = f"{abs(x) * 100:,.1f}%"
    elif fmt == NUM_FX:
        text = f"{x:.4f}"
    elif fmt == NUM_INT:
        text = f"{x:.0f}"
    else:                                                    # NUM_M and anything else
        text = f"{abs(x):,.1f}"
    return len(text) + 2                                     # "(" ... ")" or the "_)" alignment space


def _hint(ws: Worksheet, ref: str, value, fmt: str | None = None, bold: bool = False) -> None:
    """Record what a cell will show, so _fit can widen its column (formulas carry the Python value)."""
    n = shown_length(value, fmt) + (1 if bold else 0)
    if n:
        col = "".join(ch for ch in ref if ch.isalpha())
        widths = _FIT.setdefault(id(ws), {})
        widths[col] = max(widths.get(col, 0), n)


def _fit(ws: Worksheet) -> None:
    for col, n in _FIT.pop(id(ws), {}).items():
        current = ws.column_dimensions[col].width or 8.43
        if n + 1.5 > current:
            ws.column_dimensions[col].width = round(n + 1.5, 1)


def _header_cells(ws: Worksheet, row: int, labels: list[str], start_col: int = 1, height: float = 30):
    for i, label in enumerate(labels):
        _put(ws, f"{get_column_letter(start_col + i)}{row}", label, F_HEAD, fill=FILL_HEAD,
             alignment=CENTER_WRAP, border=B_HEAD)
    ws.row_dimensions[row].height = height


def _group_header(ws: Worksheet, row: int, label: str, first: str, last: str):
    ws.merge_cells(f"{first}{row}:{last}{row}")
    _put(ws, f"{first}{row}", label, F_HEAD, fill=FILL_HEAD, alignment=CENTER,
         border=Border(bottom=Side(style="thin", color=S.WHITE), left=Side(style="thin", color=S.WHITE)))
    for c in range(_col_idx(first) + 1, _col_idx(last) + 1):
        ws.cell(row=row, column=c).fill = FILL_HEAD


def _col_idx(letter: str) -> int:
    from openpyxl.utils import column_index_from_string
    return column_index_from_string(letter)


def _row_style(ws: Worksheet, row: int, first: int, last: int, fill: PatternFill | None = None,
               border: Border = B_ROW):
    for c in range(first, last + 1):
        cell = ws.cell(row=row, column=c)
        cell.border = border
        if fill is not None:
            cell.fill = fill


def _title_block(ws: Worksheet, title: str, lines: list[str], last_col: str,
                 widths: dict[str, float] | None = None):
    """Title in A1, each subtitle line wrapped across A..last_col (column widths set first)."""
    for col, w in (widths or {}).items():
        ws.column_dimensions[col].width = w
    _put(ws, "A1", title, F_TITLE)
    ws.row_dimensions[1].height = 22
    for i, line in enumerate(lines):
        _wrap(ws, "A", last_col, 2 + i, line, F_SUB)


def _page_setup(ws: Worksheet, title_rows: str | None, area: str | None):
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    if title_rows:
        ws.print_title_rows = title_rows
    if area:
        ws.print_area = area


# ---- Comparability verdict (D-058) -----------------------------------------------------------------------
# Level word and colours come from the shared palette: neutral grey for OK, amber (the outlier amber) for
# CAUTION, red for POOR. Red text on a light red fill matches the sanity warning on 'Implied Valuation'.

def _level_style(level: str) -> tuple[str, Font, PatternFill]:
    word = level.upper()
    if level == POOR:
        return word, Font(name=FONT_NAME, size=10, bold=True, color=S.NEGATIVE), FILL_PREMIUM
    if level == OK:
        return word, Font(name=FONT_NAME, size=10, bold=True, color=S.BLACK), FILL_STATS
    return word, Font(name=FONT_NAME, size=10, bold=True, color=S.BLACK), FILL_OUTLIER


def _level_line(check: ComparabilityCheck) -> str:
    return f"Comparability check: {_level_style(check.level)[0]} — {check.headline}"


def _other_sets(peer_set: PeerSetOption | None, alternatives: tuple[PeerSetOption, ...]) -> list[PeerSetOption]:
    """The other peer sets on offer, never the one already in use."""
    return [o for o in alternatives if peer_set is None or o.key != peer_set.key]


def _peer_set_line(peer_set: PeerSetOption | None) -> str:
    if peer_set is None:
        return "Peer set: custom list (edited by hand) — the peers were chosen or changed by the user."
    return f"Peer set: {peer_set.label} — {peer_set.how}"


def _company_order(result: CompsResult) -> list[tuple[CompanyComps, bool]]:
    return [(p, False) for p in result.peers] + ([(result.target, True)] if result.target else [])


def _notes_for(result: CompsResult) -> tuple[dict[str, str], list[str]]:
    """Footnote letter per company with flags, and the footnote lines."""
    letters, lines = {}, []
    for cc, _ in _company_order(result):
        if not cc.flags:
            continue
        letter = chr(ord("a") + len(letters)) if len(letters) < 26 else f"z{len(letters)}"
        letters[cc.ticker] = f"({letter})"
        lines.append(f"({letter}) {cc.company.name}: " + "; ".join(cc.flags) + ".")
    return letters, lines


# ============================================================================================
# Company Data: assumptions, raw inputs (blue), FX conversion + EV build-up (formulas)
# ============================================================================================

def _input_values(cc: CompanyComps, role: str, captive: bool = False, ntm_flag: bool = False) -> dict:
    c = cc.company
    fx = c.fx
    rp = fx.rate_price if fx else 1.0
    rf = fx.rate_financials if fx else 1.0
    re = (fx.rate_estimates if fx and fx.rate_estimates else rf) if c.estimates_currency else None
    fin = lambda v: _m(_orig(v, rf))  # noqa: E731
    est = lambda v: _m(_orig(v, re))  # noqa: E731
    return {
        "ticker": c.ticker, "name": c.name, "role": role, "captive": 1 if captive else 0,
        "ntm_flag": 1 if ntm_flag else 0, "country": c.country,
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


NUMERIC_INPUTS = {"price": NUM_PRICE, "fx_price": NUM_FX, "shares": NUM_M, "fx_fin": NUM_FX, "fx_est": NUM_FX,
                  "captive": NUM_INT, "ntm_flag": NUM_INT}
FLAG_INPUTS = ("captive", "ntm_flag")          # 1/0 switches, centred
DATE_INPUTS = {"ltm_end", "bs_date", "price_date"}


def _in(key: str, row: int) -> str:
    return f"{CD}${IN[key]}${row}"


def _write_company_data(ws: Worksheet, result: CompsResult, as_of: date) -> tuple[dict[str, int], dict[str, int]]:
    ccy = result.currency
    for i, (_, _, width) in enumerate(IN_COLS):
        ws.column_dimensions[get_column_letter(i + 1)].width = width
    _put(ws, "A1", "Company Data", F_TITLE)
    ws.row_dimensions[1].height = 22
    _put(ws, "A2", "Blue = input, original currency (millions)", F_NOTE_9)
    _put(ws, "A3", f"Black = formula · Yahoo Finance, {as_of:%d-%b-%Y}", F_NOTE_9)

    # ---- Assumptions (levers) -------------------------------------------------------------------
    _put(ws, "A4", "Assumptions", F_SECTION)
    _put(ws, "A5", "Leases in debt (1 = yes, 0 = no)")
    _put(ws, "C5", 1 if result.config.include_leases else 0, F_INPUT, NUM_INT, fill=FILL_LEVER, alignment=RIGHT)
    for fam, r in CAP_ROWS.items():
        _put(ws, f"A{r}", f"Outlier cap: {fam.replace('/', ' / ')}")
        _put(ws, f"C{r}", result.config.outlier_caps.get(fam, 1e9), F_INPUT, NUM_MULT, fill=FILL_LEVER,
             alignment=RIGHT)
    _wrap(ws, "D", "K", 5, "1 = lease liabilities count as debt in EV (IFRS 16 / ASC 842 view); 0 = excluded.")
    _wrap(ws, "D", "K", 6, "Multiples above the cap (or below 0) are shaded amber, marked * on 'Comps' and left "
                           "out of the peer statistics. Change a cap and everything updates.", last_row=9)
    _put(ws, f"A{SANITY_ROW}", "Sanity check: max gap to market")
    _put(ws, f"C{SANITY_ROW}", result.config.sanity_threshold, F_INPUT, NUM_PCT, fill=FILL_LEVER, alignment=RIGHT)
    _wrap(ws, "D", "K", SANITY_ROW, "If the median implied share price is further than this from the market "
                                    "price, 'Implied Valuation' warns that the peers may not be comparable.")
    for r in range(2, 4):
        ws.row_dimensions[r].height = 13

    # ---- Raw inputs ----------------------------------------------------------------------------------
    _put(ws, f"A{IN_SECTION_ROW}", "Inputs (original currency)", F_SECTION)
    _header_cells(ws, IN_HEADER_ROW, [label for _, label, _ in IN_COLS], height=68)
    in_rows: dict[str, int] = {}
    order = _company_order(result)
    for offset, (cc, is_target) in enumerate(order):
        r = IN_FIRST_ROW + offset
        in_rows[cc.ticker] = r
        # EV multiples are left out of the peer statistics for a captive-finance company (D-047) and for a
        # holding structure (D-065): both have a consolidated EV that is not comparable. One switch, same effect.
        captive = cc.ticker.upper() in result.config.ev_stats_exclusions or bool(cc.holding)
        # Separate switch: the NTM consensus is on a different basis from the accounts (D-066). It only
        # removes the three EV / NTM multiples; P/E NTM is per share on both sides and still counts.
        ntm_flag = bool(cc.ntm_basis)
        for key, val in _input_values(cc, "Target" if is_target else "Peer", captive, ntm_flag).items():
            ref = f"{IN[key]}{r}"
            if key in DATE_INPUTS:
                _put(ws, ref, val, F_INPUT, "dd-mmm-yy", alignment=RIGHT)
                _hint(ws, ref, val)
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                fmt = NUMERIC_INPUTS.get(key, NUM_M)
                _put(ws, ref, val, F_INPUT, fmt, alignment=CENTER if key in FLAG_INPUTS else RIGHT)
                _hint(ws, ref, val, fmt)
            else:
                wrap = key in ("ltm_basis", "ntm_basis")
                if not wrap:
                    _hint(ws, ref, val, bold=key == "name" and is_target)
                _put(ws, ref, val, F_BOLD if (key == "name" and is_target) else (F_NOTE if wrap else F_BASE),
                     alignment=Alignment(wrap_text=True, vertical="top") if wrap else LEFT)
        lines = max(math.ceil(len(str(_input_values(cc, "")[k] or "")) / (w * 1.3)) or 1
                    for k, _, w in IN_COLS if k in ("ltm_basis", "ntm_basis"))
        ws.row_dimensions[r].height = max(14, lines * 11 + 3)
        _row_style(ws, r, 1, len(IN_COLS), FILL_TARGET if is_target else None)

    # ---- FX conversion + EV build-up -------------------------------------------------------------
    sec = IN_FIRST_ROW + len(order) + 2
    _put(ws, f"A{sec}", f"EV build-up ({ccy} millions)", F_SECTION)
    _header_cells(ws, sec + 1, ["Company", "Ticker"] + [
        f"{label} ({ccy})" if key in ("price",) else label for key, label in EVB_COLS], height=32)
    evb_rows: dict[str, int] = {}
    for offset, (cc, is_target) in enumerate(order):
        r, ir = sec + 2 + offset, in_rows[cc.ticker]
        evb_rows[cc.ticker] = r
        font = F_BOLD if is_target else F_BASE
        _put(ws, f"A{r}", f"={IN['name']}{ir}", font)
        _put(ws, f"B{r}", f"={IN['ticker']}{ir}", font)
        e = EVB
        _put(ws, f"{e['fin_ccy']}{r}", f"={IN['fin_ccy']}{ir}", alignment=RIGHT)
        _put(ws, f"{e['fx']}{r}", f"={IN['fx_fin']}{ir}", fmt=NUM_FX, alignment=RIGHT)
        _put(ws, f"{e['price']}{r}", f"={IN['price']}{ir}*{IN['fx_price']}{ir}", fmt=NUM_PRICE, alignment=RIGHT)
        _put(ws, f"{e['shares']}{r}", f"={IN['shares']}{ir}", fmt=NUM_M, alignment=RIGHT)
        _put(ws, f"{e['mcap']}{r}", f"={e['price']}{r}*{e['shares']}{r}", fmt=NUM_M, alignment=RIGHT)
        for key in ("debt", "pref", "mi", "cash"):
            src = f"{IN[key]}{ir}"
            amount = f"({src}-(1-$C$5)*{IN['leases']}{ir})" if key == "debt" else src
            _put(ws, f"{e[key]}{r}", f'=IF(ISNUMBER({src}),{amount}*{IN["fx_fin"]}{ir},"n/a")',
                 fmt=NUM_M, alignment=RIGHT)
        debt, cash = f"{e['debt']}{r}", f"{e['cash']}{r}"
        _put(ws, f"{e['ev']}{r}", f'=IF(AND(ISNUMBER({debt}),ISNUMBER({cash})),'
             f'SUM({e["mcap"]}{r}:{e["mi"]}{r})-{cash},"NM")', F_BOLD, NUM_M, alignment=RIGHT)
        for spec_metric in ("revenue_ltm", "revenue_ntm", "ebitda_ltm", "ebitda_ntm", "ebit_ltm", "ebit_ntm",
                            "net_income_ltm", "net_income_ntm"):
            base, period = spec_metric.rsplit("_", 1)
            src = f"{IN[f'{METRIC_INPUT[base]}_{period}']}{ir}"
            fx = f"{IN['fx_fin' if period == 'ltm' else 'fx_est']}{ir}"
            _put(ws, f"{e[spec_metric]}{r}", f'=IF(ISNUMBER({src}),{src}*{fx},"n/a")', fmt=NUM_M, alignment=RIGHT)
        c, b = cc.company, cc.bridge
        for key, val in {"price": c.price, "fx": c.fx.rate_financials if c.fx else 1.0, **{
                k: _m(v) for k, v in {"shares": c.shares_outstanding, "mcap": b.market_cap, "debt": b.total_debt,
                                      "pref": b.preferred_equity, "mi": b.minority_interest, "cash": b.cash,
                                      "ev": b.enterprise_value}.items()},
                **{m: _m(getattr(c, m)) for m in ("revenue_ltm", "revenue_ntm", "ebitda_ltm", "ebitda_ntm",
                                                  "ebit_ltm", "ebit_ntm", "net_income_ltm", "net_income_ntm")}}.items():
            fmt = NUM_PRICE if key == "price" else NUM_FX if key == "fx" else NUM_M
            _hint(ws, f"{e[key]}{r}", val, fmt, bold=key == "ev")
        _row_style(ws, r, 1, 2 + len(EVB_COLS), FILL_TARGET if is_target else None)
    last = sec + 1 + len(order)
    rng = f"C{sec + 2}:{EVB['net_income_ntm']}{last}"
    ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"n/a"'],
                                                  font=Font(color=S.NM_GREY, italic=True)))

    ws.column_dimensions["C"].width = max(ws.column_dimensions["C"].width, 9)
    _fit(ws)
    ws.freeze_panes = "C1"
    _page_setup(ws, None, None)
    return in_rows, evb_rows


def _evb(key: str, row: int) -> str:
    return f"{CD}${EVB[key]}${row}"


# ============================================================================================
# Comps
# ============================================================================================

def _multiple_formula(num: str, den: str) -> str:
    """NM unless both are numbers and both are positive (D-026)."""
    return f'=IF(AND(ISNUMBER({num}),ISNUMBER({den})),IF(AND({num}>0,{den}>0),{num}/{den},"NM"),"NM")'


def _comps_row(ws: Worksheet, row: int, cc: CompanyComps, ir: int, er: int, is_target: bool, marker: str):
    font = F_BOLD if is_target else F_BASE
    c = CP
    fx = cc.company.fx
    name = cc.company.name + (f" {marker}" if marker else "")
    _put(ws, f"{c['name']}{row}", name, font, alignment=Alignment(wrap_text=True, vertical="center"))
    if len(name) > 36:                                   # column A is 34 wide: give long names two lines
        ws.row_dimensions[row].height = 26
    _put(ws, f"{c['ticker']}{row}", cc.ticker, font, alignment=LEFT)
    _put(ws, f"{c['ccy']}{row}", fx.original_price_currency if fx else cc.company.price_currency, alignment=CENTER)
    _put(ws, f"{c['price']}{row}", f"={_in('price', ir)}", fmt=NUM_PRICE, alignment=RIGHT)
    _put(ws, f"{c['equity']}{row}", f"={_evb('mcap', er)}", fmt=NUM_M, alignment=RIGHT)
    _put(ws, f"{c['ev']}{row}", f"={_evb('ev', er)}", fmt=NUM_M, alignment=RIGHT)
    _put(ws, f"{c['revenue']}{row}", f"={_evb('revenue_ltm', er)}", fmt=NUM_M, alignment=RIGHT)
    _put(ws, f"{c['ebitda']}{row}", f"={_evb('ebitda_ltm', er)}", fmt=NUM_M, alignment=RIGHT)
    _put(ws, f"{c['net_income']}{row}", f"={_evb('net_income_ltm', er)}", fmt=NUM_M, alignment=RIGHT)
    g, rev_ntm = f"{c['revenue']}{row}", _evb("revenue_ntm", er)
    _put(ws, f"{c['growth']}{row}",
         f'=IF(AND(ISNUMBER({rev_ntm}),ISNUMBER({g})),IF({g}>0,{rev_ntm}/{g}-1,"n/a"),"n/a")', fmt=NUM_PCT,
         alignment=RIGHT)
    eb = f"{c['ebitda']}{row}"
    _put(ws, f"{c['margin']}{row}", f'=IF(AND(ISNUMBER({eb}),ISNUMBER({g})),IF({g}>0,{eb}/{g},"n/a"),"n/a")',
         fmt=NUM_PCT, alignment=RIGHT)
    visible = {"revenue_ltm": f"{c['revenue']}{row}", "ebitda_ltm": f"{c['ebitda']}{row}",
               "net_income_ltm": f"{c['net_income']}{row}"}
    for spec in MULTIPLE_SPECS:
        num = f"{c['ev']}{row}" if spec.numerator == "ev" else f"{c['equity']}{row}"
        den = visible.get(spec.metric, _evb(spec.metric, er))
        _put(ws, f"{c[spec.key]}{row}", _multiple_formula(num, den), font, NUM_MULT, alignment=RIGHT)
        _hint(ws, f"{c[spec.key]}{row}", cc.multiples[spec.key].value, NUM_MULT, is_target)
    co, b = cc.company, cc.bridge
    rev, ntm, ebitda = co.revenue_ltm, co.revenue_ntm, co.ebitda_ltm
    local_price = co.price / fx.rate_price if fx and fx.rate_price else co.price
    for key, val, fmt in (("ticker", cc.ticker, None), ("price", local_price, NUM_PRICE),
                          ("equity", _m(b.market_cap), NUM_M), ("ev", _m(b.enterprise_value), NUM_M),
                          ("revenue", _m(rev), NUM_M), ("ebitda", _m(ebitda), NUM_M),
                          ("net_income", _m(co.net_income_ltm), NUM_M),
                          ("growth", ntm / rev - 1 if ntm and rev and rev > 0 else None, NUM_PCT),
                          ("margin", ebitda / rev if ebitda is not None and rev and rev > 0 else None, NUM_PCT)):
        _hint(ws, f"{c[key]}{row}", val, fmt, is_target)


def _helper_row(ws: Worksheet, row: int, ir: int):
    """Statistics basis (hidden): the multiple if it counts, else blank. Live, so caps and flags can change.

    A multiple counts if it is a number, between 0 and its cap, and:
      * for an EV multiple, the company is not flagged as a captive finance arm or a holding structure on
        'Company Data' (D-047, D-065): its consolidated EV is not comparable to the other peers';
      * for an EV / NTM multiple, the company's NTM consensus is not flagged as being on a different basis
        from its accounts (D-066). P/E NTM is not affected: price and earnings are both per share.
    """
    _put(ws, f"{HELPER_FLAG}{row}", f"={_in('captive', ir)}", F_HELPER, NUM_INT, alignment=RIGHT)
    _put(ws, f"{HELPER_NTM}{row}", f"={_in('ntm_flag', ir)}", F_HELPER, NUM_INT, alignment=RIGHT)
    for spec, hcol in zip(MULTIPLE_SPECS, HELPER_COLS):
        col, cap = CP[spec.key], CAP_CELLS[spec.family]
        valid = f'IF(ISNUMBER({col}{row}),IF(AND({col}{row}>=0,{col}{row}<={cap}),{col}{row},""),"")'
        if spec.numerator == "ev":
            if spec.period == "NTM":
                valid = f'IF(${HELPER_NTM}{row}=1,"",{valid})'
            valid = f'IF(${HELPER_FLAG}{row}=1,"",{valid})'
        _put(ws, f"{hcol}{row}", f"={valid}", F_HELPER, NUM_MULT, alignment=RIGHT)


def ntm_band_text(config) -> str:
    """The NTM-to-LTM revenue band as printed in the legend and on 'Notes' ('0.7x–1.5x')."""
    band = config.ntm_basis_band
    return f"{band[0]:g}x–{band[1]:g}x" if band else "the allowed band"


def dagger_text() -> str:
    """Legend wording for † (EV multiple left out: captive finance arm or holding structure)."""
    return ("† EV multiple left out of the statistics: captive finance arm or holding structure. Consolidated EV "
            "is not comparable to the other peers' (a finance arm's lending debt inflates it; a holding structure "
            "counts its minority shareholders at book value, which understates it), so the EV multiples are shown "
            "but not counted; P/E still counts. Flag set on 'Company Data' (D-047, D-065).")


def section_text(config) -> str:
    """Legend wording for § (EV / NTM multiple left out: consensus on a different basis from the accounts)."""
    return (f"§ EV / NTM multiple left out of the statistics: next-twelve-month consensus revenue is outside "
            f"{ntm_band_text(config)} of last-twelve-month revenue (the band is widened by the company's own latest "
            f"reported growth), so the estimate is on a different basis from the accounts (D-066). P/E NTM still "
            f"counts. Flag set on 'Company Data'.")


def _legend(ws: Worksheet, row: int, config) -> int:
    """Colour key: a sample cell in column B, its meaning wrapped across C:S."""
    _put(ws, f"A{row}", "Legend", F_BOLD)
    entries = [
        ("1,234.5", Font(name=FONT_NAME, size=9, color=S.INPUT_BLUE), None,
         "Blue font: hardcoded input (on 'Company Data'). Change it and every sheet recalculates."),
        ("1,234.5", Font(name=FONT_NAME, size=9), None, "Black font: formula."),
        ("(12.0%)", Font(name=FONT_NAME, size=9, bold=True, color=S.POSITIVE), FILL_DISCOUNT,
         "Green: the target trades at a DISCOUNT to the peer median (cheaper than peers, potentially "
         "undervalued). Applies to the target's multiples and the premium / (discount) row."),
        ("15.0%", Font(name=FONT_NAME, size=9, bold=True, color=S.NEGATIVE), FILL_PREMIUM,
         "Red: the target trades at a PREMIUM to the peer median (more expensive than peers, potentially "
         "overvalued)."),
        ("12.5%", Font(name=FONT_NAME, size=9, color=S.POSITIVE), None,
         "Growth and margins: green font = positive, red font = negative."),
        ("128.9x*", Font(name=FONT_NAME, size=9), FILL_OUTLIER,
         "Amber with *: outlier above its cap on 'Company Data' (or negative). Shown, but excluded from the "
         "statistics."),
        ("24.9x†", Font(name=FONT_NAME, size=9), FILL_OUTLIER, dagger_text()),
        ("24.9x§", Font(name=FONT_NAME, size=9), FILL_OUTLIER, section_text(config)),
        ("Name ‡", Font(name=FONT_NAME, size=9), None,
         "‡ Curated peer: chosen by judgment (peers_overrides.yaml) because the industry classification puts the "
         "target in the wrong group. See 'Peer Selection'."),
        ("NM", Font(name=FONT_NAME, size=9, italic=True, color=S.NM_GREY), None,
         "Not meaningful: negative, zero or missing denominator. n/a = not available."),
        ("Median", Font(name=FONT_NAME, size=9, bold=True), FILL_STATS,
         "Grey rows: peer statistics (exclude the target, NM and outliers)."),
        ("Target", Font(name=FONT_NAME, size=9, bold=True), FILL_TARGET, "Light blue row: the target company."),
    ]
    for sample, font, fill, text in entries:
        row += 1
        cell = _put(ws, f"B{row}", sample, font, alignment=Alignment(horizontal="right", vertical="top"))
        if fill is not None:
            cell.fill = fill
        _wrap(ws, CP["ccy"], LAST_COL, row, text, F_NOTE_9)
    return row + 1


def _write_comps(ws: Worksheet, result: CompsResult, in_rows: dict[str, int], evb_rows: dict[str, int],
                 selection: PeerSelection | None, as_of: date, fx_date: date, failures: dict[str, str],
                 comparability: ComparabilityCheck, peer_set: PeerSetOption | None = None) -> _Layout:
    t, ccy, peers = result.target, result.currency, list(result.peers)
    for i, (_, _, w, _) in enumerate(COMPS_COLS):
        ws.column_dimensions[get_column_letter(i + 1)].width = w
    ws.column_dimensions[HELPER_GAP].width = 3
    for hcol in (*HELPER_COLS, HELPER_FLAG, HELPER_NTM):
        ws.column_dimensions[hcol].width = 8

    # Everything in A:B stays inside A:B (that block is frozen), so nothing is cut when scrolling right.
    title = f"{t.company.name} ({t.ticker})" if t else "Peer group"
    ws.merge_cells("A1:B1")
    _put(ws, "A1", title, F_TITLE, alignment=Alignment(wrap_text=True, vertical="center"))
    ws.row_dimensions[1].height = 22 if len(title) <= 34 else 38
    # Comparability verdict: row 1 right of the title (columns C..S). Nothing else lives there, so no row
    # shifts: the table, the frozen panes (C7) and the print titles keep their addresses.
    _, level_font, level_fill = _level_style(comparability.level)
    _wrap(ws, CP["ccy"], LAST_COL, 1, _level_line(comparability), level_font)
    for c in range(_col_idx(CP["ccy"]), _col_idx(LAST_COL) + 1):
        ws.cell(row=1, column=c).fill = level_fill
    ws[f"{CP['ccy']}1"].alignment = Alignment(wrap_text=True, vertical="center", horizontal="left")
    _put(ws, "A2", "Stale snapshot · Yahoo Finance" if selection and selection.recorded
         else "Trading comparables", F_BOLD)
    _put(ws, "A3", f"Market data as of {as_of:%d-%b-%Y}", F_SUB)
    _put(ws, "A4", f"Reporting currency: {ccy} (in millions)", F_SUB)
    lines = [f"Per-share data in the local trading currency; multiples in x. FX: spot rates of {fx_date:%d-%b-%Y}."]
    if selection is None and peer_set is not None:
        lines.insert(0, _peer_set_line(peer_set))
    if selection is not None and peer_set is None:
        lines.insert(0, f"Peers: custom list (edited by hand), {len(peers)} peers. Scores on 'Peer Selection'; "
                        f"definitions on 'Notes'.")
    elif selection is not None and peer_set.key != "auto":
        lines.insert(0, f"Peers: the \"{peer_set.label}\" set, {len(peers)} peers. {peer_set.how.rstrip('.')}. "
                        f"Scores on 'Peer Selection'; definitions on 'Notes'.")
    elif selection is not None:
        cfg, cand = selection.config, selection.candidates
        manual = [p.ticker for p in peers if p.ticker in cand.index and bool(cand.loc[p.ticker, "manual"])]
        curated = [p.ticker for p in peers if p.ticker in cand.index and bool(cand.get("curated", {}).get(p.ticker))
                   and p.ticker not in manual]
        n_auto = len(peers) - len(manual) - len(curated)
        parts = []
        if curated and selection.curated is not None:
            parts.append(f"{len(curated)} curated ‡ ('{selection.curated.label}', peers_overrides.yaml: "
                         f"{selection.curated.rationale})")
        if n_auto:
            basis = ("business description, classification, margin, growth and size" if selection.uses_descriptions
                     else "classification, margin, growth and size")
            parts.append(f"{n_auto} screened (ranked on {basis}; market cap "
                         f"{selection.band_x[0]:.2g}x–{selection.band_x[1]:g}x of target"
                         f"{', size floor applied' if selection.size_floor_applied else ''}; region {cfg.region})")
        if manual:
            parts.append(f"{len(manual)} added manually ({', '.join(manual)})")
        lines.insert(0, "Peers: " + " + ".join(parts) + ". Scores on 'Peer Selection'; definitions on 'Notes'.")
    _wrap(ws, CP["ccy"], LAST_COL, 2, "\n".join(lines), F_NOTE_9, last_row=4)
    for r in (2, 3, 4):
        ws.row_dimensions[r].height = 14

    # ---- Headers: merged groups + column headers ----------------------------------------------------
    _group_header(ws, GROUP_ROW, "", CP["name"], CP["ticker"])
    for label, first, last in GROUPS:
        _group_header(ws, GROUP_ROW, label, CP[first], CP[last])
    heads = []
    for key, label, _, _ in COMPS_COLS:
        if key in ("equity", "ev", "revenue", "ebitda", "net_income"):
            label = f"{label} ({ccy}m)"
        heads.append(label)
    _header_cells(ws, HEAD_ROW, heads, height=40)
    _put(ws, f"{HELPER_COLS[0]}{GROUP_ROW}", "Statistics basis: valid multiples only (NM and outliers removed)",
         F_HELPER)
    for spec, hcol in zip(MULTIPLE_SPECS, HELPER_COLS):
        _put(ws, f"{hcol}{HEAD_ROW}", spec.label, F_HELPER, alignment=CENTER_WRAP)
    _put(ws, f"{HELPER_FLAG}{HEAD_ROW}", "Captive / holding flag", F_HELPER, alignment=CENTER_WRAP)
    _put(ws, f"{HELPER_NTM}{HEAD_ROW}", "NTM basis flag", F_HELPER, alignment=CENTER_WRAP)

    letters, note_lines = _notes_for(result)
    width = len(COMPS_COLS)
    curated = set()
    if selection is not None and "curated" in selection.candidates:
        curated = set(selection.candidates.index[selection.candidates["curated"].astype(bool)])
    markers = {p.ticker: " ".join(x for x in ("‡" if p.ticker in curated else "", letters.get(p.ticker, "")) if x)
               for p in peers}
    all_nm = tuple(s.key for s in MULTIPLE_SPECS if all(p.multiples[s.key].is_nm for p in peers))

    # ---- Peers -----------------------------------------------------------------------------------------
    rows: dict[str, int] = {}
    row = FIRST_ROW
    for cc in peers:
        _comps_row(ws, row, cc, in_rows[cc.ticker], evb_rows[cc.ticker], False, markers[cc.ticker])
        _helper_row(ws, row, in_rows[cc.ticker])
        _row_style(ws, row, 1, width)
        rows[cc.ticker] = row
        row += 1
    first, last = FIRST_ROW, row - 1

    # ---- Peer statistics -------------------------------------------------------------------------------
    stats: dict[str, int] = {}
    for label, template in STAT_ROWS:
        border = B_STATS_TOP if label == "Max" else B_ROW
        _put(ws, f"A{row}", label, F_BOLD, alignment=LEFT)
        for key in ("growth", "margin"):
            r = f"{CP[key]}${first}:{CP[key]}${last}"
            _put(ws, f"{CP[key]}{row}", f'=IF(COUNT({r})=0,"n/a",{template.format(r=r)})', F_BOLD, NUM_PCT,
                 alignment=RIGHT)
        for spec, col, hcol in zip(MULTIPLE_SPECS, MULT_COLS, HELPER_COLS):
            r = f"{hcol}${first}:{hcol}${last}"
            _put(ws, f"{col}{row}", f'=IF(COUNT({r})=0,"NM",{template.format(r=r)})', F_BOLD, NUM_MULT,
                 alignment=RIGHT)
            _hint(ws, f"{col}{row}", result.stats[spec.key].get(STAT_ATTR[label]), NUM_MULT, bold=True)
        _row_style(ws, row, 1, width, FILL_STATS, border)
        stats[label] = row
        row += 1
    _put(ws, f"A{row}", N_LABEL, F_HELPER, alignment=LEFT)
    for col, hcol in zip(MULT_COLS, HELPER_COLS):
        _put(ws, f"{col}{row}", f"=COUNT({hcol}${first}:{hcol}${last})", F_HELPER, NUM_INT, alignment=RIGHT)
    count_row = row
    row += 2

    # ---- Target -----------------------------------------------------------------------------------------
    if t:
        _comps_row(ws, row, t, in_rows[t.ticker], evb_rows[t.ticker], True, letters.get(t.ticker, ""))
        _row_style(ws, row, 1, width, FILL_TARGET, Border(top=RULE, bottom=RULE))
        rows[t.ticker] = row
        target_row = row
        row += 1
        _put(ws, f"A{row}", "Premium / (discount) to peer median", F_LABEL_IT, alignment=LEFT)
        for col in MULT_COLS:
            tc, med = f"{col}{target_row}", f"{col}${stats['Median']}"
            _put(ws, f"{col}{row}", f'=IF(AND(ISNUMBER({tc}),ISNUMBER({med})),{tc}/{med}-1,"NM")', F_BOLD, NUM_PCT,
                 alignment=RIGHT)
        _row_style(ws, row, 1, width, None, Border(bottom=RULE))
        premium_row = row
        row += 1
    end_row = row - 1

    # ---- Conditional formatting (live) -------------------------------------------------------------------
    cf = ws.conditional_formatting
    grey = Font(color=S.NM_GREY, italic=True)
    cf.add(f"{CP['price']}{FIRST_ROW}:{LAST_COL}{end_row}", CellIsRule(operator="equal", formula=['"NM"'], font=grey))
    cf.add(f"{CP['price']}{FIRST_ROW}:{LAST_COL}{end_row}", CellIsRule(operator="equal", formula=['"n/a"'], font=grey))
    for key in ("growth", "margin"):
        rng, tl = f"{CP[key]}{FIRST_ROW}:{CP[key]}{end_row}", f"{CP[key]}{FIRST_ROW}"
        cf.add(rng, FormulaRule(formula=[f"AND(ISNUMBER({tl}),{tl}>0)"], font=Font(color=S.POSITIVE)))
        cf.add(rng, FormulaRule(formula=[f"AND(ISNUMBER({tl}),{tl}<0)"], font=Font(color=S.NEGATIVE)))
    outlier_dxf = DifferentialStyle(fill=FILL_OUTLIER,
                                    numFmt=NumberFormat(numFmtId=300, formatCode=NUM_MULT_OUTLIER))
    captive_dxf = DifferentialStyle(fill=FILL_OUTLIER,
                                    numFmt=NumberFormat(numFmtId=301, formatCode=NUM_MULT_CAPTIVE))
    ntm_dxf = DifferentialStyle(fill=FILL_OUTLIER,
                                numFmt=NumberFormat(numFmtId=302, formatCode=NUM_MULT_NTM))
    for spec in MULTIPLE_SPECS:
        col, cap = CP[spec.key], CAP_CELLS[spec.family]
        tl = f"{col}{first}"
        if spec.numerator == "ev":                      # captive / holding: listed first, so it wins over §
            cf.add(f"{col}{first}:{col}{last}",
                   Rule(type="expression", dxf=captive_dxf, formula=[f"AND(ISNUMBER({tl}),${HELPER_FLAG}{first}=1)"]))
            if spec.period == "NTM":                    # NTM consensus on a different basis: § on EV / NTM only
                cf.add(f"{col}{first}:{col}{last}",
                       Rule(type="expression", dxf=ntm_dxf,
                            formula=[f"AND(ISNUMBER({tl}),${HELPER_NTM}{first}=1)"]))
        cf.add(f"{col}{first}:{col}{last}",
               Rule(type="expression", dxf=outlier_dxf, formula=[f"AND(ISNUMBER({tl}),OR({tl}>{cap},{tl}<0))"]))
        if t:
            tc, med = f"{col}{target_row}", f"{col}${stats['Median']}"
            both = f"ISNUMBER({tc}),ISNUMBER({med})"
            cf.add(tc, FormulaRule(formula=[f"AND({both},{tc}<{med})"], font=Font(color=S.POSITIVE, bold=True)))
            cf.add(tc, FormulaRule(formula=[f"AND({both},{tc}>{med})"], font=Font(color=S.NEGATIVE, bold=True)))
            pc = f"{col}{premium_row}"
            cf.add(pc, FormulaRule(formula=[f"AND(ISNUMBER({pc}),{pc}<0)"], fill=FILL_DISCOUNT,
                                   font=Font(color=S.POSITIVE, bold=True)))
            cf.add(pc, FormulaRule(formula=[f"AND(ISNUMBER({pc}),{pc}>0)"], fill=FILL_PREMIUM,
                                   font=Font(color=S.NEGATIVE, bold=True)))

    # ---- Legend & notes -------------------------------------------------------------------------------------
    row += 1
    row = _legend(ws, row, result.config)
    row += 1
    _put(ws, f"A{row}", "Notes", F_BOLD)
    general = [
        f"EV = market cap + total debt (incl. leases if switched on) + preferred + minority interest – cash & "
        f"ST investments; all figures converted to {ccy} at spot FX of {fx_date:%d-%b-%Y}. Build-up on 'Company Data'.",
        "LTM = last four reported quarters; NTM = time-weighted blend of current and next fiscal-year consensus. "
        "Revenue growth NTM = NTM ÷ LTM revenue – 1.",
        "Statistics exclude the target, NM and outliers; percentiles = PERCENTILE (inclusive). Full sources and "
        "definitions on 'Notes'.",
    ]
    if all_nm:
        names = ", ".join(SPECS_BY_KEY[k].label for k in all_nm)
        cols = ", ".join(CP[k] for k in all_nm)
        general.append(f"{names}: NM for every peer (the data source has no consensus for these), so the "
                       f"column{'s are' if len(all_nm) > 1 else ' is'} hidden (column{'s' if len(all_nm) > 1 else ''} "
                       f"{cols}; unhide to show).")
    items = [(f"{i}.", line) for i, line in enumerate(general, 1)]
    items += [(line.split(" ", 1)[0], line.split(" ", 1)[1]) for line in note_lines]
    if failures:
        items.append(("", "Peers dropped (no usable data): " + "; ".join(f"{k}: {v}" for k, v in failures.items())))
    for mark, text in items:
        _put(ws, f"B{row}", mark, F_NOTE_9, alignment=Alignment(horizontal="right", vertical="top"))
        _wrap(ws, CP["ccy"], LAST_COL, row, text, F_NOTE_9)
        row += 1

    # ---- Sheet setup ------------------------------------------------------------------------------------------
    _fit(ws)
    for k in all_nm:
        ws.column_dimensions[CP[k]].hidden = True
    # Statistics basis + the two flags: working columns, grouped and hidden (click "+" above column T to show)
    ws.column_dimensions.group(HELPER_COLS[0], HELPER_NTM, hidden=True, outline_level=1)
    ws.freeze_panes = f"C{FIRST_ROW}"
    _page_setup(ws, f"{GROUP_ROW}:{HEAD_ROW}", f"A1:{LAST_COL}{row}")
    return _Layout(in_rows, evb_rows, rows, stats, count_row, first, last, all_nm)


# ============================================================================================
# Implied Valuation + football field
# ============================================================================================

IV_BANNER_ROW = 3
NAMED_CELLS = ("NetDebt", "SharesOut", "FX")


def _write_implied(ws: Worksheet, result: CompsResult, lay: _Layout, as_of: date,
                   comparability: ComparabilityCheck, peer_set: PeerSetOption | None,
                   alternatives: tuple[PeerSetOption, ...], tp: TargetPrice,
                   weights: dict[str, float] | None = None) -> dict[str, int]:
    """Implied share price at the peer 25th / median / 75th percentile multiples, the peer-implied target
    price block, the target's equity bridge in named cells (NetDebt, SharesOut, FX), a live sanity check
    and the football field."""
    t, ccy = result.target, result.currency
    local = t.company.fx.original_price_currency if t.company.fx else t.company.price_currency
    widths = {get_column_letter(c): 10.5 for c in range(1, 14)} | {"A": 18, "B": 13, "L": 12, "M": 13, "N": 3}
    _title_block(ws, f"{t.company.name} ({t.ticker})", [
        f"Implied Valuation  |  Market data as of {as_of:%d-%b-%Y}  |  {ccy} in millions; share prices in "
        f"{local} (trading currency)",
    ], "M", widths)
    ir, er = lay.cd_input[t.ticker], lay.cd_evb[t.ticker]
    _group_header(ws, IV_GROUP_ROW, "", "A", "B")
    _group_header(ws, IV_GROUP_ROW, "Peer multiple", "C", "E")
    _group_header(ws, IV_GROUP_ROW, f"Implied enterprise value ({ccy}m)", "F", "H")
    _group_header(ws, IV_GROUP_ROW, f"Implied share price ({local})", "I", "K")
    _group_header(ws, IV_GROUP_ROW, "", "L", "M")
    _header_cells(ws, IV_HEAD_ROW, ["Multiple", f"Target metric ({ccy}m)", "25th pct", "Median", "75th pct",
                                    "@ 25th", "@ median", "@ 75th", "@ 25th", "@ median", "@ 75th",
                                    f"Current price ({local})", "Upside / (downside) @ median"], height=32)
    rows: dict[str, int] = {}
    row = IV_FIRST_ROW
    c = t.company
    market_local = c.price / c.fx.rate_price if c.fx and c.fx.rate_price else c.price
    for spec in MULTIPLE_SPECS:
        col = CP[spec.key]
        iv = result.implied[spec.key]
        _put(ws, f"A{row}", spec.label, F_BOLD, alignment=LEFT)
        _put(ws, f"B{row}", f"={_evb(spec.metric, er)}", fmt=NUM_M, alignment=RIGHT)
        _hint(ws, f"B{row}", _m(iv.metric_value), NUM_M)
        for src, dst in (("25th percentile", "C"), ("Median", "D"), ("75th percentile", "E")):
            _put(ws, f"{dst}{row}", f"=Comps!${col}${lay.stats[src]}", fmt=NUM_MULT, alignment=RIGHT)
        for (mcol, evcol, pcol), point in zip((("C", "F", "I"), ("D", "G", "J"), ("E", "H", "K")),
                                              (iv.low, iv.mid, iv.high)):
            # EV multiples give EV; P/E gives equity value, so add the bridge back to show EV.
            plus_bridge = "+NetDebt" if spec.numerator == "equity" else ""
            implied_ev = (f'IF(AND(ISNUMBER({mcol}{row}),ISNUMBER($B{row})),IF($B{row}>0,'
                          f'{mcol}{row}*$B{row}{plus_bridge},"NM"),"NM")')
            if spec.numerator == "ev" and spec.period == "NTM":
                # If the target's own NTM consensus is on a different basis from its accounts (flag on
                # 'Company Data', D-066), peer multiple x its NTM figure would mix two different businesses
                # (today's net debt belongs to the accounts, not to the consensus): NM, live with the flag.
                implied_ev = f'IF({_in("ntm_flag", ir)}=1,"NM",{implied_ev})'
            _put(ws, f"{evcol}{row}", f'=IF(ISNUMBER(NetDebt),{implied_ev},"NM")', fmt=NUM_M, alignment=RIGHT)
            # Implied price = (EV - net debt and other claims) / shares, in the trading currency
            price_formula = f'=IF(ISNUMBER({evcol}{row}),({evcol}{row}-NetDebt)/SharesOut/FX,"NM")'
            if spec.numerator == "equity":
                price_formula = (f'=IF(AND(ISNUMBER({mcol}{row}),ISNUMBER($B{row})),'
                                 f'IF($B{row}>0,{mcol}{row}*$B{row}/SharesOut/FX,"NM"),"NM")')
            _put(ws, f"{pcol}{row}", price_formula,
                 F_BOLD if pcol == "J" else F_BASE, NUM_PRICE, alignment=RIGHT)
            if point is not None:
                _hint(ws, f"{evcol}{row}", _m(point.enterprise_value), NUM_M)
                _hint(ws, f"{pcol}{row}", point.share_price_local, NUM_PRICE, pcol == "J")
        _put(ws, f"L{row}", f"={_in('price', ir)}", fmt=NUM_PRICE, alignment=RIGHT)
        _hint(ws, f"L{row}", market_local, NUM_PRICE)
        _put(ws, f"M{row}", f'=IF(ISNUMBER(J{row}),J{row}/L{row}-1,"NM")', fmt=NUM_PCT, alignment=RIGHT)
        _row_style(ws, row, 1, 13)
        if spec.key in lay.hidden:
            ws.row_dimensions[row].hidden = True          # NM for every peer: hidden, like on 'Comps'
        rows[spec.key] = row
        row += 1
    last = row - 1
    cf = ws.conditional_formatting
    grey = Font(color=S.NM_GREY, italic=True)
    cf.add(f"B{IV_FIRST_ROW}:M{last}", CellIsRule(operator="equal", formula=['"NM"'], font=grey))
    cf.add(f"B{IV_FIRST_ROW}:M{last}", CellIsRule(operator="equal", formula=['"n/a"'], font=grey))
    cf.add(f"M{IV_FIRST_ROW}:M{last}", FormulaRule(formula=[f"AND(ISNUMBER(M{IV_FIRST_ROW}),M{IV_FIRST_ROW}>0)"],
                                                   font=Font(color=S.POSITIVE)))
    cf.add(f"M{IV_FIRST_ROW}:M{last}", FormulaRule(formula=[f"AND(ISNUMBER(M{IV_FIRST_ROW}),M{IV_FIRST_ROW}<0)"],
                                                   font=Font(color=S.NEGATIVE)))

    # Live note under the table, empty unless the target's NTM consensus is flagged as being on a different
    # basis from its accounts (D-066): then the three EV / NTM rows above are NM and this says why.
    ws.merge_cells(f"A{last + 1}:M{last + 1}")
    _put(ws, f"A{last + 1}",
         f'=IF({_in("ntm_flag", ir)}=1,"EV / NTM rows are NM: the target\'s NTM consensus is on a different basis '
         f'from its accounts (D-066), so a peer EV / NTM multiple cannot be applied to it.","")',
         F_NOTE_9, alignment=Alignment(wrap_text=True, vertical="center", horizontal="left"))

    # ---- Peer-implied target price: the headline of the sheet, built from the table above ------------------------
    row = _write_target_price(ws, result, lay, rows, last + 3, tp, weights, comparability, local)

    # ---- Target equity bridge: named cells used by every implied-price formula above --------------------------
    row += 1
    _put(ws, f"A{row}", f"Target equity bridge ({ccy} millions)", F_SECTION)
    b = t.bridge
    bridge_rows = [
        ("Total debt (incl. leases if switched on)", f"={_evb('debt', er)}", _m(b.total_debt), NUM_M, None),
        ("+ Preferred equity", f"={_evb('pref', er)}", _m(b.preferred_equity), NUM_M, None),
        ("+ Minority interest", f"={_evb('mi', er)}", _m(b.minority_interest), NUM_M, None),
        ("– Cash & short-term investments", f"={_evb('cash', er)}", _m(b.cash), NUM_M, None),
        ("Net debt and other claims", '=IF(AND(ISNUMBER({d}),ISNUMBER({c})),SUM({d},{p},{m})-{c},"NM")', _m(b.equity_to_ev_bridge), NUM_M, "NetDebt"),
        ("Shares outstanding (m, basic)", f"={_evb('shares', er)}", _m(c.shares_outstanding), NUM_M, "SharesOut"),
        (f"FX: {ccy} per 1 {local}", f"={_in('fx_price', ir)}", c.fx.rate_price if c.fx else 1.0, NUM_FX, "FX"),
    ]
    first_bridge = row + 1
    refs = {}
    for i, (label, formula, value, fmt, name) in enumerate(bridge_rows):
        r = first_bridge + i
        refs[i] = f"D{r}"
        if "{d}" in formula:
            formula = formula.format(d=refs[0], p=refs[1], m=refs[2], c=refs[3])
        bold = name == "NetDebt"
        _put(ws, f"A{r}", label, F_BOLD if bold else F_BASE, alignment=LEFT)
        _put(ws, f"D{r}", formula, F_BOLD if bold else F_BASE, fmt, alignment=RIGHT)
        _hint(ws, f"D{r}", value, fmt, bold)
        if name:
            _put(ws, f"E{r}", name, F_HELPER, alignment=LEFT)
            ws.parent.defined_names[name] = DefinedName(name, attr_text=f"'{IV_SHEET}'!$D${r}")
        _row_style(ws, r, 1, 4, None, Border(top=RULE, bottom=GRID) if bold else B_ROW)
    row = first_bridge + len(bridge_rows) + 1

    # ---- Sanity check (D-046): is the peer-implied value in the same ballpark as the market? ------------------
    _put(ws, f"A{row}", "Sanity check", F_SECTION)
    san = result.sanity
    first_san = row + 1
    sanity_rows = [
        (f"Median of the implied prices at the peer median ({local})",
         f'=IF(COUNT(J{IV_FIRST_ROW}:J{last})=0,"NM",MEDIAN(J{IV_FIRST_ROW}:J{last}))', san.central_price, NUM_PRICE),
        (f"Market share price ({local})", f"=L{IV_FIRST_ROW}", san.market_price, NUM_PRICE),
        ("Gap: median implied vs market", f'=IF(ISNUMBER(D{first_san}),D{first_san}/D{first_san + 1}-1,"NM")',
         san.gap, NUM_PCT),
        ("Warning threshold (set on 'Company Data')", f"={SANITY_CELL}", san.threshold, NUM_PCT),
    ]
    for i, (label, formula, value, fmt) in enumerate(sanity_rows):
        r = first_san + i
        _put(ws, f"A{r}", label, alignment=LEFT)
        _put(ws, f"D{r}", formula, fmt=fmt, alignment=RIGHT)
        _hint(ws, f"D{r}", value, fmt)
        _row_style(ws, r, 1, 4)
    gap, thr = f"$D${first_san + 2}", f"$D${first_san + 3}"
    ws.merge_cells(f"A{IV_BANNER_ROW}:M{IV_BANNER_ROW}")
    _put(ws, f"A{IV_BANNER_ROW}",
         f'=IF(AND(ISNUMBER({gap}),ABS({gap})>{thr}),"WARNING: peer set may not be comparable. The median implied '
         f'share price is "&TEXT(ABS({gap}),"0%")&IF({gap}>0," above"," below")&" the market price (threshold "'
         f'&TEXT({thr},"0%")&"). Check that the peers share the target\'s business model, growth and margins.","")',
         Font(name=FONT_NAME, size=10, bold=True, color=S.NEGATIVE),
         alignment=Alignment(wrap_text=True, vertical="center", horizontal="left"))
    ws.row_dimensions[IV_BANNER_ROW].height = 30
    cf.add(f"A{IV_BANNER_ROW}:M{IV_BANNER_ROW}",
           FormulaRule(formula=[f"LEN($A${IV_BANNER_ROW})>0"], fill=FILL_PREMIUM))
    row = first_san + len(sanity_rows) + 1
    _wrap(ws, "A", "M", row, "Implied EV = peer multiple × target metric (P/E: implied equity value, plus NetDebt "
                             "to show EV). Implied price = (implied EV – NetDebt) ÷ SharesOut ÷ FX. Multiples are "
                             "the peer statistics on 'Comps'; the bridge comes from 'Company Data'.")
    row += 2

    # ---- Comparability verdict (D-058) --------------------------------------------------------------------------
    # STATIC text on purpose: the verdict uses screening data (candidate scores, margins, growth of the
    # whole candidate list) that is not in the workbook, so it cannot be a formula. It was assessed at export
    # with the settings then in force. The implied-price check above stays live and reacts to the levers.
    _put(ws, f"A{row}", "Comparability check", F_SECTION)
    row += 1
    _, level_font, level_fill = _level_style(comparability.level)
    _wrap(ws, "A", "M", row, _level_line(comparability), level_font)
    for c in range(1, 14):
        ws.cell(row=row, column=c).fill = level_fill
    row += 1
    for f in comparability.reasons:
        _wrap(ws, "A", "M", row, f"- {f.text.rstrip('.')}.", F_BASE)
        row += 1
    for n in comparability.notes:                        # information, not a warning (shown also when OK)
        _wrap(ws, "A", "M", row, f"- Note: {n.rstrip('.')}.", F_BASE)
        row += 1
    if comparability.unmeasured:
        _wrap(ws, "A", "M", row, "- Not measurable: " + "; ".join(comparability.unmeasured) + ".", F_BASE)
        row += 1
    _wrap(ws, "A", "M", row, _peer_set_line(peer_set), F_BASE)
    row += 1
    others = _other_sets(peer_set, alternatives)
    if others:
        _put(ws, f"A{row}", "Other peer sets available for this company (re-run the comps with one of them "
                            "to see its multiples):", F_BOLD)
        row += 1
        for o in others:
            _wrap(ws, "A", "M", row, f"- {o.label}: {o.how}", F_BASE)
            row += 1
    _wrap(ws, "A", "M", row, "This verdict was assessed when the file was exported, with the peers and "
                             "settings then in force. It does not change if you edit the blue cells. The "
                             "implied-price check above is live and does.", F_NOTE)
    chart_anchor = row + 2

    # ---- Football field data (live; #N/A hides a bar if a multiple becomes NM) ----------------------------
    shown = [s for s in MULTIPLE_SPECS if result.implied[s.key].mid is not None]
    lab, xlo, xhi, y1, y2 = IV_CHART_COLS
    _put(ws, f"{lab}{IV_GROUP_ROW}", "Football field data (feeds the chart)", F_HELPER)
    for col_, h in zip(IV_CHART_COLS, ["Multiple", "Low (25th)", "High (75th)", "y", "y"]):
        _put(ws, f"{col_}{IV_HEAD_ROW}", h, F_HELPER, alignment=CENTER)
    chart_rows = []
    for i, spec in enumerate(shown):
        r, src = IV_FIRST_ROW + i, rows[spec.key]
        y = len(shown) - i
        _put(ws, f"{lab}{r}", f"=A{src}", F_HELPER)
        _put(ws, f"{xlo}{r}", f"=IF(ISNUMBER(I{src}),I{src},NA())", F_HELPER, NUM_PRICE)
        _put(ws, f"{xhi}{r}", f"=IF(ISNUMBER(K{src}),K{src},NA())", F_HELPER, NUM_PRICE)
        _hint(ws, f"{xlo}{r}", result.implied[spec.key].low.share_price_local, NUM_PRICE)
        _hint(ws, f"{xhi}{r}", result.implied[spec.key].high.share_price_local, NUM_PRICE)
        _put(ws, f"{y1}{r}", y, F_HELPER)
        _put(ws, f"{y2}{r}", y, F_HELPER)
        chart_rows.append(r)
    cur = IV_FIRST_ROW + len(shown)
    _put(ws, f"{lab}{cur}", "Current share price", F_HELPER)
    _put(ws, f"{xlo}{cur}", f"=L{IV_FIRST_ROW}", F_HELPER, NUM_PRICE)
    _put(ws, f"{xhi}{cur}", f"=L{IV_FIRST_ROW}", F_HELPER, NUM_PRICE)
    _put(ws, f"{y1}{cur}", 0.4, F_HELPER)
    _put(ws, f"{y2}{cur}", len(shown) + 0.6, F_HELPER)

    if shown:
        chart = _football_field(ws, chart_rows, cur, len(shown), local, t.company.name)
        ws.add_chart(chart, f"A{chart_anchor}")

    for col_ in IV_CHART_COLS:
        ws.column_dimensions[col_].width = 11
    ws.column_dimensions[lab].width = 20
    _fit(ws)
    ws.freeze_panes = f"A{IV_FIRST_ROW}"
    chart_bottom = chart_anchor + 2 * len(shown) + 8
    _page_setup(ws, f"{IV_GROUP_ROW}:{IV_HEAD_ROW}", f"A1:M{chart_bottom}")
    return rows


PEER_IMPLIED_SENTENCE = ("Peer-implied: the price at which the target would trade on its peers' multiples. Not a "
                         "forecast or a recommendation; educational, not investment advice.")
CHECK_RELATION_SENTENCE = ("The comparability check uses a different, deliberately robust figure: the median across "
                           "all multiples of the price at the peer median (D-046). The target price above is a "
                           "weighted average over the multiples marked as used (D-067), so the two can differ.")
WEIGHTS_SENTENCE = ("Weights are rescaled over the multiples actually used (column 'Weight used'), so the inputs do "
                    "not have to add up to 100%. 'Status' is as exported; 'Eligible' and everything to its right "
                    "recalculate live.")


def _default_weight_inputs(tp: TargetPrice, weights: dict[str, float] | None) -> dict[str, float]:
    """Blue weight cell per multiple.

    No weights given: equal weight on every multiple the Python target price uses, 0% on the others.
    Weights given: the user's raw weights rescaled to add up to 100% over all eight multiples (a multiple
    not named has 0). Either way the sheet rescales again over the multiples that are eligible, so the
    blend is always a weighted average.
    """
    if weights is None:
        used = {line.key for line in tp.used}
        return {s.key: (1.0 / len(used) if s.key in used else 0.0) for s in MULTIPLE_SPECS}
    raw = clean_weights(weights) or {}
    total = sum(raw.get(s.key, 0.0) for s in MULTIPLE_SPECS)
    return {s.key: (raw.get(s.key, 0.0) / total if total > 0 else 0.0) for s in MULTIPLE_SPECS}


def _write_target_price(ws: Worksheet, result: CompsResult, lay: _Layout, iv_rows: dict[str, int], start: int,
                        tp: TargetPrice, weights: dict[str, float] | None, comparability: ComparabilityCheck,
                        local: str) -> int:
    """Peer-implied target price block. Returns the first free row below it.

    One row per multiple: weight (blue input) | allowed for this company type (blue 1/0, written by Python)
    | eligible (live 1/0) | weight used (live) | implied price at the peers' 25th / median / 75th percentile
    (links to the implied table above) | status text. Below: the weighted prices, the current price and the
    difference. A multiple is ELIGIBLE when its three prices are numbers above zero, enough peers are in its
    statistics and the structural switch is 1: the same rules as comps.calc.target_price.
    """
    t = result.target
    row = start
    _put(ws, f"A{row}", "Peer-implied target price", F_SECTION)
    row += 1
    _header_cells(ws, row, ["Multiple", "Weight (input)", "Allowed for this company type (1 = yes)",
                            "Eligible (1 = yes)", "Weight used", f"Price @ 25th ({local})", "Price @ median",
                            "Price @ 75th", "Status"], height=58)
    ws.merge_cells(f"I{row}:M{row}")
    for c in range(_col_idx("J"), _col_idx("M") + 1):
        ws.cell(row=row, column=c).fill = FILL_HEAD
    first = row + 1
    last = first + len(MULTIPLE_SPECS) - 1
    min_row = last + 2                       # the minimum-peers input sits two rows below the table
    min_cell = f"$B${min_row}"
    inputs = _default_weight_inputs(tp, weights)
    left_out = {x.key: x.reason for x in tp.left_out}
    # Structural switch: an EV multiple means nothing for a bank or insurer, nor for a target that is itself
    # a holding structure (its EV counts minorities at book value). Only P/E is allowed then.
    ev_blocked = tp.financial or bool(t.holding)
    w_rng, e_rng = f"$B${first}:$B${last}", f"$D${first}:$D${last}"
    denom = f"SUMPRODUCT({w_rng},{e_rng})"          # sum of weight x eligible
    prices = {"low": tp.low, "mid": tp.mid, "high": tp.high}
    for i, spec in enumerate(MULTIPLE_SPECS):
        r, src = first + i, iv_rows[spec.key]
        _put(ws, f"A{r}", spec.label, F_BOLD, alignment=LEFT)
        _put(ws, f"B{r}", inputs[spec.key], F_INPUT, NUM_PCT, alignment=RIGHT)
        allowed = 0 if (spec.numerator == "ev" and ev_blocked) else 1
        _put(ws, f"C{r}", allowed, F_INPUT, NUM_INT, alignment=CENTER)
        # Eligible = prices are numbers AND all above zero AND enough peers AND allowed for this company type.
        # Nested IFs, so that a text "NM" is never compared with a number.
        n_peers = f"Comps!${CP[spec.key]}${lay.count_row}"
        _put(ws, f"D{r}", f"=IF(AND(ISNUMBER(F{r}),ISNUMBER(G{r}),ISNUMBER(H{r})),"
                          f"IF(AND(F{r}>0,G{r}>0,H{r}>0,{n_peers}>={min_cell},C{r}=1),1,0),0)",
             F_BASE, NUM_INT, alignment=CENTER)
        # Weight used = weight x eligible, rescaled so the used weights add up to 100%.
        _put(ws, f"E{r}", f"=IF({denom}>0,B{r}*D{r}/{denom},0)", F_BASE, NUM_PCT, alignment=RIGHT)
        for col, pcol in (("F", "I"), ("G", "J"), ("H", "K")):          # links to the implied table
            _put(ws, f"{col}{r}", f"={pcol}{src}", F_BASE, NUM_PRICE, alignment=RIGHT)
        iv = result.implied[spec.key]
        for col, point in (("F", iv.low), ("G", iv.mid), ("H", iv.high)):
            if point is not None and point.share_price_local is not None:
                _hint(ws, f"{col}{r}", point.share_price_local, NUM_PRICE)
        status = "used" if spec.key in {x.key for x in tp.used} else f"left out: {left_out.get(spec.key, 'no valid price')}"
        _wrap(ws, "I", "M", r, status, F_NOTE)
        _row_style(ws, r, 1, 13)
        _hint(ws, f"B{r}", inputs[spec.key], NUM_PCT)
    grey = Font(color=S.NM_GREY, italic=True)
    ws.conditional_formatting.add(f"F{first}:H{last}", CellIsRule(operator="equal", formula=['"NM"'], font=grey))
    # Greyed-out weight used for the multiples that are not eligible
    ws.conditional_formatting.add(f"E{first}:E{last}",
                                  FormulaRule(formula=[f"$D{first}=0"], font=Font(color=S.NM_GREY, italic=True)))

    # Sum of the weight inputs, and the minimum number of peers a multiple needs (blue input)
    sum_row = last + 1
    _put(ws, f"A{sum_row}", "Sum of weights", F_LABEL_IT, alignment=LEFT)
    _put(ws, f"B{sum_row}", f"=SUM({w_rng})", F_BOLD, NUM_PCT, alignment=RIGHT)
    _put(ws, f"E{sum_row}", f"=SUM($E${first}:$E${last})", F_BOLD, NUM_PCT, alignment=RIGHT)
    _row_style(ws, sum_row, 1, 13, None, Border(top=RULE, bottom=GRID))
    _put(ws, f"A{min_row}", "Min. peers needed", F_BASE, alignment=LEFT)
    _put(ws, f"B{min_row}", MIN_PEERS, F_INPUT, NUM_INT, fill=FILL_LEVER, alignment=RIGHT)
    _wrap(ws, "C", "M", min_row, "A median of two peers is not a benchmark: a multiple with fewer peers than this "
                                 "in its statistics (row 'Peers in statistics' on 'Comps') gets no weight.")
    _row_style(ws, min_row, 1, 13)

    # Weighted prices: low / mid / high sit under the three price columns. NM when nothing is eligible.
    row = min_row + 2
    price_row = row
    none = f'{denom}=0'
    _put(ws, f"A{row}", "Peer-implied target price", F_BOLD, alignment=LEFT)
    for col, key, pcol in (("F", "low", "F"), ("G", "mid", "G"), ("H", "high", "H")):
        formula = f'=IF({none},"NM",SUMPRODUCT($E${first}:$E${last},{pcol}${first}:{pcol}${last}))'
        if col == "G":                                     # the headline: the mid price is the strongest cell
            _put(ws, f"{col}{row}", formula, Font(name=FONT_NAME, size=13, bold=True, color=S.NAVY), NUM_PRICE,
                 fill=FILL_TARGET, alignment=RIGHT,
                 border=Border(left=Side(style="medium", color=S.NAVY), right=Side(style="medium", color=S.NAVY),
                               top=Side(style="medium", color=S.NAVY), bottom=Side(style="medium", color=S.NAVY)))
        else:
            _put(ws, f"{col}{row}", formula, F_BOLD, NUM_PRICE, fill=FILL_STATS, alignment=RIGHT)
        if prices[key] is not None:
            _hint(ws, f"{col}{row}", prices[key], NUM_PRICE, bold=True)
    _put(ws, f"I{row}", f"{local}: weighted average of the prices above (weights in 'Weight used')", F_NOTE,
         alignment=LEFT)
    ws.row_dimensions[row].height = 22
    row += 1
    cur_row = row
    _put(ws, f"A{row}", f"Current share price ({local})", F_BASE, alignment=LEFT)
    _put(ws, f"G{row}", f"=L{IV_FIRST_ROW}", F_BASE, NUM_PRICE, alignment=RIGHT)
    _row_style(ws, row, 1, 13)
    row += 1
    _put(ws, f"A{row}", "Upside / (downside) vs current price", F_BOLD, alignment=LEFT)
    _put(ws, f"G{row}", f'=IF(AND(ISNUMBER(G{price_row}),ISNUMBER(G{cur_row})),IF(G{cur_row}>0,'
                        f'G{price_row}/G{cur_row}-1,"NM"),"NM")', F_BOLD, NUM_PCT, alignment=RIGHT)
    if tp.upside is not None:
        _hint(ws, f"G{row}", tp.upside, NUM_PCT, bold=True)
    _row_style(ws, row, 1, 13, None, Border(bottom=RULE))
    cf = ws.conditional_formatting
    cf.add(f"G{price_row}:G{cur_row}", CellIsRule(operator="equal", formula=['"NM"'], font=grey))
    cf.add(f"G{row}", CellIsRule(operator="equal", formula=['"NM"'], font=grey))
    cf.add(f"G{row}", FormulaRule(formula=[f"AND(ISNUMBER(G{row}),G{row}>0)"], font=Font(color=S.POSITIVE, bold=True)))
    cf.add(f"G{row}", FormulaRule(formula=[f"AND(ISNUMBER(G{row}),G{row}<0)"], font=Font(color=S.NEGATIVE, bold=True)))
    row += 1

    # The comparability verdict, copied here when it is a warning, so the warning sits next to the number
    if comparability.level != OK:
        _, level_font, level_fill = _level_style(comparability.level)
        _wrap(ws, "A", "M", row, _level_line(comparability), level_font)
        for c in range(1, 14):
            ws.cell(row=row, column=c).fill = level_fill
        row += 1
    # The figure the comparability check uses, with its numbers: same sentence as the app (comps.ui.view).
    # Imported here, not at module level, so that importing this module stays light.
    from comps.ui.view import cross_check_text
    lines = [(PEER_IMPLIED_SENTENCE, F_BASE), (WEIGHTS_SENTENCE, F_NOTE_9), (CHECK_RELATION_SENTENCE, F_NOTE_9)]
    cross = cross_check_text(result)
    if cross:
        lines.append((cross, F_NOTE_9))
    for text, font in lines:
        _wrap(ws, "A", "M", row, text, font)
        row += 1
    return row


def _rich(size: int = 900, bold: bool = False, color: str = S.BLACK) -> RichText:
    cp = CharacterProperties(sz=size, b=bold, solidFill=color, latin=None)
    return RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=cp), endParaRPr=cp)])


def _football_field(ws: Worksheet, chart_rows: list[int], cur_row: int, n: int, local: str,
                    name: str) -> ScatterChart:
    """Horizontal bars = scatter lines from the 25th to the 75th percentile price; current price = vertical line."""
    lab, xlo, xhi, y1, y2 = IV_CHART_COLS
    ch = ScatterChart()
    ch.title = f"{name}: implied share price ({local}), peer 25th–75th percentile"
    ch.style = 2
    ch.roundedCorners = False
    ch.legend = None
    ch.height = max(6.5, 1.25 * n + 3.0)
    ch.width = 24
    ch.scatterStyle = "lineMarker"

    def series(r: int, color: str, width_pt: float, dash: str | None = None) -> Series:
        xs = Reference(ws, min_col=_col_idx(xlo), max_col=_col_idx(xhi), min_row=r)
        ys = Reference(ws, min_col=_col_idx(y1), max_col=_col_idx(y2), min_row=r)
        s = Series(ys, xs)
        s.tx = SeriesLabel(strRef=StrRef(f"'{IV_SHEET}'!${lab}${r}"))
        s.marker.symbol = "none"
        s.smooth = False
        ln = LineProperties(solidFill=color, w=int(width_pt * 12700), prstDash=dash)
        ln.cap = "flat"
        s.graphicalProperties = GraphicalProperties(ln=ln)
        return s

    for r in chart_rows:
        s = series(r, S.NAVY, 14)
        s.dLbls = DataLabelList(dLbl=[
            DataLabel(idx=0, dLblPos="l", showSerName=True, showCatName=True, showVal=False, showLegendKey=False,
                      separator="   ", numFmt="#,##0", txPr=_rich(800)),
            DataLabel(idx=1, dLblPos="r", showCatName=True, showSerName=False, showVal=False, showLegendKey=False,
                      numFmt="#,##0", txPr=_rich(800)),
        ])
        s.dLbls.showVal = False
        ch.series.append(s)
    cur = series(cur_row, S.NEGATIVE, 1.75, dash="dash")
    cur.dLbls = DataLabelList(dLbl=[DataLabel(idx=1, dLblPos="t", showSerName=True, showCatName=True,
                                              showVal=False, showLegendKey=False, separator=": ", numFmt="#,##0",
                                              txPr=_rich(800, bold=True, color=S.NEGATIVE))])
    cur.dLbls.showVal = False
    ch.series.append(cur)

    ch.x_axis.title = f"Share price ({local})"
    ch.x_axis.number_format = "#,##0"
    ch.x_axis.majorGridlines = None
    ch.x_axis.delete = False
    ch.x_axis.txPr = _rich(800)
    ch.y_axis.scaling.min = 0
    ch.y_axis.scaling.max = n + 1
    ch.y_axis.majorGridlines = None
    ch.y_axis.delete = True
    ch.plot_area.layout = Layout(manualLayout=ManualLayout(x=0.22, y=0.12, w=0.70, h=0.72))
    return ch


# ============================================================================================
# Notes
# ============================================================================================

def _write_notes(ws: Worksheet, result: CompsResult, lay: _Layout, as_of: date, fx_date: date,
                 failures: dict[str, str]):
    ccy = result.currency
    _title_block(ws, "Notes, Sources and Definitions", [f"Reporting currency {ccy}; market data as of "
                                                         f"{as_of:%d-%b-%Y}; FX as of {fx_date:%d-%b-%Y}."],
                 "I", dict(zip("ABCDEFGHI", [30, 12, 14, 13, 11, 14, 34, 44, 10])))
    row = 4

    def section(title: str):
        nonlocal row
        row += 1
        _put(ws, f"A{row}", title, F_SECTION)
        row += 1

    def para(lines: list[str]):
        nonlocal row
        for i, text in enumerate(lines, 1):
            _put(ws, f"A{row}", f"{i}.", F_BASE, alignment=Alignment(horizontal="right", vertical="top"))
            _wrap(ws, "B", "I", row, text, F_BASE)
            row += 1

    section("Sources")
    para([
        f"Market data, financial statements and consensus estimates: Yahoo Finance via the unofficial yfinance "
        f"library (may be incomplete or delayed). Latest price date {as_of:%d-%b-%Y}.",
        "Peer universe and industry classification: financedatabase. Peer screening and scores: 'Peer Selection'.",
        "All hardcoded figures are on 'Company Data' in each company's original currency.",
    ])
    section("Definitions")
    para([
        "Enterprise value (EV) = market capitalisation + total debt (incl. lease liabilities when the switch on "
        "'Company Data' = 1) + preferred equity + minority interest – cash & equivalents and short-term "
        "investments. Missing debt or cash makes EV unavailable. Unreported preferred equity and minority interest are omitted.",
        "Market capitalisation = share price × basic shares outstanding across all share classes (not fully "
        "diluted).",
        "LTM = sum of the last four reported quarters (latest fiscal year where four quarters are not available). "
        "EBIT = reported operating income; EBITDA = EBIT + D&A from the cash-flow statement; net income "
        "attributable to common shareholders. As reported, not adjusted for non-recurring items.",
        "NTM = time-weighted blend of current and next fiscal-year consensus mean estimates. NTM EBITDA and EBIT "
        "consensus is not available from the data source (NM). NTM net income = NTM EPS × current shares.",
        "Revenue growth NTM = NTM revenue ÷ LTM revenue – 1. EBITDA margin = LTM EBITDA ÷ LTM revenue.",
        "NM = not meaningful: negative, zero or missing denominator, or negative EV. n/a = not available.",
        "Outliers: multiples above the caps on 'Company Data' (or below zero) are shaded amber, marked * and "
        "excluded from the peer statistics.",
        "Peer statistics exclude the target, NM and outliers. Percentiles = PERCENTILE (inclusive, linear "
        "interpolation), as Excel PERCENTILE.INC.",
        "Implied valuation: peer 25th percentile / median / 75th percentile multiple × target metric = implied EV "
        "(P/E: implied equity value); implied price = (EV – debt – preferred – minority interest + cash) ÷ shares, "
        "converted to the target's trading currency. The bridge sits in named cells NetDebt, SharesOut and FX "
        "on 'Implied Valuation'.",
        f"Sanity check: if the median of the implied share prices at the peer median multiples is more than "
        f"{result.config.sanity_threshold:.0%} away from the market price (threshold editable on 'Company Data'), "
        f"'Implied Valuation' warns that the peer set may not be comparable. A large gap usually means the peers "
        f"differ in business model, growth or margins, not that the stock is mispriced.",
    ])
    section("Peer selection judgment")
    para([
        "Peers are screened automatically in two stages. First a wide candidate pool: companies whose business "
        "description is closest to the target's (sentence embeddings), companies in the same industry, and the "
        "closest neighbours of the best matches, within the target's sector and adjacent sectors. Then each "
        "candidate gets market data and a 0–100 score: business similarity, classification, EBITDA margin, "
        "revenue growth and size (see 'Peer Selection'). The weights were tuned against the peer groups "
        "companies name in their own filings and checked on companies not used for tuning.",
        "A hand-picked peer set (peers_overrides.yaml, with its rationale) is used only when the user chooses it; "
        "its peers are marked ‡ on 'Comps'. Peers the user adds are marked 'manually added'.",
    ])
    cc_ = ComparabilityConfig()
    section("Comparability check")
    para([
        "One verdict on whether the peers look like a fair benchmark for the target: OK, CAUTION or POOR, "
        "shown at the top of 'Comps' and with its reasons on 'Implied Valuation'. It uses two kinds of "
        "evidence. Fundamentals are direct: a different EBITDA margin or revenue growth means a different kind "
        "of business. Valuation is indirect: a premium can be deserved, so on its own it proves little.",
        f"Fundamentals gap: the target's EBITDA margin differs from the peer median by at least "
        f"{cc_.margin_gap_pts:g} percentage points, or its NTM revenue growth by at least "
        f"{cc_.growth_gap_pts:g} points. Valuation gap: a headline multiple (EV/EBITDA LTM, EV/Revenue LTM, "
        f"P/E NTM) is at least {cc_.valuation_ratio:g}x the peer median or less than 1/{cc_.valuation_ratio:g} "
        f"of it, or the peer-implied share price is more than {result.config.sanity_threshold:.0%} from the "
        f"market price (the sanity check).",
        f"POOR: a fundamentals gap (EBITDA margin or revenue growth) together with a valuation gap (multiples or "
        f"implied price), or an extreme valuation gap alone: the target at {cc_.valuation_ratio_extreme:g}x the "
        f"peer median or more (no premium is plausible that far out), or a peer-implied share price at least "
        f"{cc_.valuation_ratio_extreme:g}x away from the market price in either direction (or an implied equity "
        f"value at or below zero). CAUTION: one line of evidence alone "
        f"(a fundamentals gap alone, or a valuation gap alone), or too little data to judge. OK: enough data "
        f"and nothing flagged. A margin gap and a growth gap together, with no valuation gap, are only "
        f"CAUTION in the finished table (the stricter two-gap rule applies only to screening data, before the "
        f"comps are built).",
        "For financial companies (banks and insurers) the valuation line uses P/E only, because enterprise "
        "value is not meaningful for them.",
        f"A median needs at least {cc_.min_obs} peers with data behind it; a set of fewer than "
        f"{cc_.min_peers} peers is flagged. A measure that cannot be computed is reported as not measurable, "
        f"never silently passed.",
        "The verdict is computed when the file is exported and stays as text: it depends on screening data that "
        "is not in the workbook. Only the implied-price check on 'Implied Valuation' recalculates. Reference: "
        "DECISIONS D-058; calibration in benchmark/results/step3/comparability.md. The thresholds above are "
        "the defaults of ComparabilityConfig.",
    ])
    section("Captive finance (automakers and equipment makers) and the † sign")
    para([
        "Companies such as GM (GM Financial), Ford (Ford Credit), Toyota, BMW, Mercedes-Benz and Deere own finance "
        "arms that lend to customers and dealers. Consolidated debt includes that lending book, which funds "
        "receivables rather than the industrial business, so consolidated EV and every EV multiple are overstated.",
        "Preferred method: industrial EV (exclude the finance arm's debt and cash, and value the finance arm "
        "separately at book or P/B). The data source only publishes consolidated totals with no segment split, so "
        "that adjustment is not possible here.",
        "Method used: companies listed in captive_finance.yaml are flagged (1 in the 'EV multiples left out' column "
        "on 'Company Data'), shown with an amber cell and † on 'Comps', and their EV multiples are excluded from "
        "the peer statistics. P/E is unaffected (equity value and net income are both after the finance arm) and "
        "still counts. Set the flag to 0 to include a company, or 1 to exclude another one.",
        "Limits: the list is curated and covers material finance arms only; a company that is not listed is "
        "treated as industrial. A heuristic warning (total debt above market cap) flags other possible cases.",
    ])
    section("Holding structures (D-065) and the † sign")
    para([
        "† EV multiple left out of the statistics: captive finance arm or holding structure. A holding structure "
        "is a listed company that consolidates a business it only partly owns (for example a family holding "
        "that owns 41% of the operating company it reports in full). Enterprise value adds the minority "
        "shareholders at BOOK value while everything else in EV is at market value, so EV is far too low for "
        "the consolidated EBITDA and its EV multiples look cheap for no real reason.",
        "Test used: minority interest of at least 30% of market cap AND minorities taking at least 40% of the "
        "latest year's net income; or a holding company in the same table that reports the same business as "
        "a listed company it partly owns and carries that company's other shareholders as minority interest (at "
        "least 10% of its market cap). Such a company is flagged with the same switch as a captive finance arm (1 in the 'EV "
        "multiples left out' column on 'Company Data'): its EV multiples are shown, marked † and left out of "
        "the peer statistics; P/E still counts. If the TARGET is a holding structure, no EV multiple enters "
        "its peer-implied target price.",
    ])
    section("NTM consensus on a different basis (D-066) and the § sign")
    para([
        section_text(result.config),
        "Why: NTM revenue should be LTM revenue plus a year of growth. When it is far away from that, the usual "
        "cause is that the two are not the same business: the consensus already includes an announced "
        "acquisition, excludes a business being sold or spun off, or defines revenue differently from the "
        "accounts (gross against net for exchanges and asset managers). EV is built from today's balance sheet, "
        "so EV / NTM revenue, EBITDA and EBIT would divide two different companies. P/E NTM is per share on "
        "both sides and still counts.",
        "Method used: the flag is the blue input 'NTM consensus on a different basis (1 = yes)' on 'Company "
        "Data'. Set to 1, the company's three EV / NTM multiples are shown in amber with § and left out of the "
        "statistics. Change the flag and every statistic follows. When the TARGET carries the flag, its EV / "
        "NTM rows on 'Implied Valuation' are NM, because a peer multiple cannot be applied to a figure from a "
        "different business.",
    ])
    section("Peer-implied target price (D-067)")
    para([
        PEER_IMPLIED_SENTENCE,
        "How it is built: the implied share prices on 'Implied Valuation' (peer 25th percentile, median and "
        "75th percentile multiple) are blended with weights into one low / mid / high price. By default every "
        "multiple that gives a valid price gets the same weight. The weights are blue inputs; they are "
        "rescaled over the multiples actually used, so they do not have to add up to 100%. Upside / (downside) "
        "= mid price ÷ current share price – 1.",
        f"Left out, with the reason shown in the 'Status' column: a multiple that is NM for the target; a multiple "
        f"with fewer than {MIN_PEERS} peers in its statistics (editable on the sheet); an implied price at or "
        f"below zero at any of the three points (net debt larger than the implied EV); every EV multiple when "
        f"the target is a holding structure; and a multiple with a weight of zero. For a bank or insurer only "
        f"P/E is used, because enterprise value is not meaningful for them (the 'Allowed for this company type' "
        f"column).",
        CHECK_RELATION_SENTENCE,
    ])

    # ---- FX rates (formulas: follow the inputs on Company Data) -------------------------------------------
    section(f"FX rates used (units of {ccy} per 1 unit of currency, spot as of {fx_date:%d-%b-%Y})")
    _header_cells(ws, row, ["Currency", f"Rate to {ccy}", "Used for", "Source cell"], height=20)
    row += 1
    seen: dict[str, tuple[str, list[str]]] = {}
    for cc, _ in _company_order(result):
        fx, ir = cc.company.fx, lay.cd_input[cc.ticker]
        if fx is None:
            continue
        for code, key, use in ((fx.original_price_currency, "fx_price", "share prices"),
                               (fx.original_financial_currency, "fx_fin", "financial statements"),
                               (fx.original_estimates_currency, "fx_est", "estimates")):
            if not code:
                continue
            ref, uses = seen.setdefault(code, (f"{IN[key]}{ir}", []))
            if use not in uses:
                uses.append(use)
    for code, (ref, uses) in sorted(seen.items()):
        _put(ws, f"A{row}", code)
        _put(ws, f"B{row}", f"={CD}{ref}", fmt=NUM_FX, alignment=RIGHT)
        _put(ws, f"C{row}", ", ".join(uses))
        _hint(ws, f"C{row}", ", ".join(uses))
        _put(ws, f"D{row}", f"Company Data!{ref}", F_NOTE)
        _row_style(ws, row, 1, 4)
        row += 1

    # ---- Data dates --------------------------------------------------------------------------------------------
    section("Data dates")
    _header_cells(ws, row, ["Company", "Ticker", "Price date", "Balance sheet", "LTM to", "Fiscal year end",
                            "LTM basis", "NTM basis"], height=20)
    row += 1
    for cc, is_target in _company_order(result):
        ir = lay.cd_input[cc.ticker]
        font = F_BOLD if is_target else F_BASE
        _put(ws, f"A{row}", f"={_in('name', ir)}", font)
        _put(ws, f"B{row}", f"={_in('ticker', ir)}", font)
        _hint(ws, f"A{row}", cc.company.name, bold=is_target)
        _hint(ws, f"B{row}", cc.ticker, bold=is_target)
        for col, key in (("C", "price_date"), ("D", "bs_date"), ("E", "ltm_end")):
            _put(ws, f"{col}{row}", f'=IF({_in(key, ir)}="","n/a",{_in(key, ir)})', fmt="dd-mmm-yy", alignment=RIGHT)
        for col, key in (("F", "fye"), ("G", "ltm_basis"), ("H", "ntm_basis")):
            _put(ws, f"{col}{row}", f'=IF({_in(key, ir)}="","n/a",{_in(key, ir)})', F_NOTE if col != "F" else F_BASE,
                 alignment=Alignment(wrap_text=True, vertical="top"))
        _row_style(ws, row, 1, 8, FILL_TARGET if is_target else None)
        row += 1

    # ---- Company-specific notes -----------------------------------------------------------------------------
    _, note_lines = _notes_for(result)
    if note_lines or failures:
        section("Company-specific data flags")
        for line in note_lines:
            _wrap(ws, "A", "I", row, line, F_NOTE_9)
            row += 1
        if failures:
            _wrap(ws, "A", "I", row, "Peers dropped (no usable data): " +
                  "; ".join(f"{k}: {v}" for k, v in failures.items()), F_NOTE_9)
            row += 1
    _fit(ws)
    _page_setup(ws, None, f"A1:I{row}")


# ============================================================================================
# Peer Selection sheet
# ============================================================================================

def _write_selection(ws: Worksheet, sel: PeerSelection, chosen: list[str], peer_set: PeerSetOption | None = None,
                     alternatives: tuple[PeerSetOption, ...] = ()):
    t = sel.target
    comp_cols = [label for _, label, _ in SCORE_COMPONENTS]
    n_cols = 11 + len(comp_cols) + 3            # ticker .. margin, similarity, components, score, in comps, note
    last = get_column_letter(n_cols)
    widths = dict(zip([get_column_letter(i) for i in range(1, n_cols + 1)],
                      [12, 30, 14, 15, 18, 26, 11, 9, 9, 9, 9] + [9] * len(comp_cols) + [8, 8, 70]))
    _title_block(ws, f"Peer Selection: {t.name} ({t.ticker})", [
        f"{t.sector} > {t.industry_group} > {t.industry}  |  market cap ${t.market_cap_usd / 1e9:,.1f}bn  |  "
        f"size band {sel.band_x[0]:.2g}x–{sel.band_x[1]:g}x"
        f"{' (size floor applied)' if sel.size_floor_applied else ''}  |  region {sel.config.region}  |  "
        f"screened {sel.as_of:%d-%b-%Y}. Values are model outputs pasted as hardcodes (blue).",
        _peer_set_line(peer_set) + ("  Rows shaded blue below are the peers this rule chose (In comps = Yes)."
                                    if peer_set is not None else "")], last, widths)
    _put(ws, "A4", "Funnel", F_SECTION)
    _header_cells(ws, 5, ["Step", "Companies", "Detail"])
    r = 6
    for f in sel.funnel:
        _put(ws, f"A{r}", f["step"], F_BASE)
        _put(ws, f"B{r}", f["count"], F_INPUT, "#,##0", alignment=RIGHT)
        _put(ws, f"C{r}", f["detail"], F_BASE)
        _row_style(ws, r, 1, 3)
        r += 1
    r += 1
    others = _other_sets(peer_set, alternatives)
    if others:
        _put(ws, f"A{r}", "Other peer sets available for this company", F_SECTION)
        r += 1
        for o in others:
            _wrap(ws, "A", last, r, f"{o.label}: {o.how} ({len(o.tickers)} companies: {', '.join(o.tickers)})",
                  F_SUB)
            r += 1
        r += 1
    _wrap(ws, "A", last, r, score_method_text(sel.config) + " Business similarity: cosine similarity of the "
          "companies' business descriptions, rescaled so 1 = the target's nearest neighbour and 0 = the median "
          "company in its sector.", F_SUB)
    ws.row_dimensions[r].height = 28
    r += 1
    heads = ["Ticker", "Company", "Country", "Match", "Found via", "Industry", "Market cap ($bn)",
             "Size vs target", "Revenue growth", "EBITDA margin", "Description similarity",
             *[f"{c} pts" for c in comp_cols], "Score", "In comps", "Rationale / data flags"]
    _header_cells(ws, r, heads, height=30)
    r += 1
    fmts = [None, None, None, None, None, None, NUM_PRICE, NUM_MULT, NUM_PCT, NUM_PCT, '0.00',
            *['0.0'] * len(comp_cols), '0.0']
    for sym, row in sel.candidates.iterrows():
        vals = [sym, row["name"], row["country"], row["match"], row["route"], row["industry"],
                row["market_cap_usd"] / 1e9, row["size_x"], row["revenue_growth"], row["ebitda_margin"],
                row["description_similarity"], *[row[c] for c, _, _ in SCORE_COMPONENTS], row["score"]]
        for i, (v, fmt) in enumerate(zip(vals, fmts)):
            if v is not None and isinstance(v, float) and v != v:  # NaN
                v = None
            num = isinstance(v, (int, float)) and not isinstance(v, bool)
            _put(ws, f"{get_column_letter(i + 1)}{r}", v, F_INPUT if num else F_BASE, fmt,
                 alignment=RIGHT if num else LEFT)
            _hint(ws, f"{get_column_letter(i + 1)}{r}", v, fmt)
        in_col, note_col = get_column_letter(n_cols - 1), get_column_letter(n_cols)
        _put(ws, f"{in_col}{r}", "Yes" if sym in chosen else "", F_BOLD, alignment=CENTER)
        note = row["rationale"] + (f" | FLAG: {row['flags']}" if row["flags"] else "")
        _put(ws, f"{note_col}{r}", note, F_NOTE, alignment=Alignment(wrap_text=True, vertical="top"))
        ws.row_dimensions[r].height = max(14, math.ceil(len(note) / (70 * 1.3)) * 11 + 3)
        _row_style(ws, r, 1, n_cols, FILL_TARGET if peer_set is not None and sym in chosen else None)
        r += 1
    _fit(ws)
    _page_setup(ws, None, None)


# ============================================================================================
# Public API
# ============================================================================================

def default_filename(result: CompsResult, as_of: date | None = None) -> str:
    everyone = list(result.peers) + ([result.target] if result.target else [])
    as_of = as_of or max(cc.company.data_date for cc in everyone)
    stem = result.target.ticker if result.target else "peers"
    return f"{stem}_comps_{as_of:%Y-%m-%d}.xlsx"


def build_workbook(result: CompsResult, selection: PeerSelection | None = None,
                   failures: dict[str, str] | None = None, as_of: date | None = None,
                   peer_set: PeerSetOption | None = None, alternatives: tuple[PeerSetOption, ...] = (),
                   comparability: ComparabilityCheck | None = None, *,
                   weights: dict[str, float] | None = None) -> Workbook:
    """Build the comps workbook in memory.

    peer_set: the set the comps were built from (None = a hand-edited list); alternatives: the OTHER sets
    available for this company; comparability: the verdict (computed here when not given); weights: multiple
    key -> weight for the peer-implied target price (None = equal weight on every multiple that gives a valid
    price). Weights need not add up to 100%: the workbook rescales them over the multiples it can use.
    """
    everyone = list(result.peers) + ([result.target] if result.target else [])
    as_of = as_of or max(cc.company.data_date for cc in everyone)
    fx_dates = [cc.company.fx.fx_date for cc in everyone if cc.company.fx]
    fx_date = max(fx_dates) if fx_dates else as_of
    failures = failures or {}
    alternatives = tuple(alternatives)
    if comparability is None:
        comparability = assess_comps(result, alternatives=tuple(o.label for o in alternatives))
    # The Python target price decides the default weights and the status texts; it also validates the weights.
    tp = target_price(result, weights) if result.target else None

    wb = Workbook()
    comps_ws = wb.active
    comps_ws.title = CP_SHEET
    iv_ws = wb.create_sheet(IV_SHEET) if result.target else None
    cd_ws = wb.create_sheet(CD_SHEET)
    notes_ws = wb.create_sheet(NT_SHEET)
    in_rows, evb_rows = _write_company_data(cd_ws, result, as_of)
    lay = _write_comps(comps_ws, result, in_rows, evb_rows, selection, as_of, fx_date, failures, comparability,
                       peer_set)
    if iv_ws is not None:
        _write_implied(iv_ws, result, lay, as_of, comparability, peer_set, alternatives, tp, weights)
    _write_notes(notes_ws, result, lay, as_of, fx_date, failures)
    if selection is not None:
        _write_selection(wb.create_sheet(PS_SHEET), selection, [p.ticker for p in result.peers], peer_set,
                         alternatives)
    for ws in wb.worksheets:
        ws.sheet_properties.tabColor = S.NAVY if ws.title == CP_SHEET else None
    wb.active = 0
    wb.calculation = CalcProperties(fullCalcOnLoad=True)   # Excel computes every formula on open
    return wb


def workbook_bytes(result: CompsResult, selection: PeerSelection | None = None,
                   failures: dict[str, str] | None = None, as_of: date | None = None,
                   peer_set: PeerSetOption | None = None, alternatives: tuple[PeerSetOption, ...] = (),
                   comparability: ComparabilityCheck | None = None, *,
                   weights: dict[str, float] | None = None) -> bytes:
    """The .xlsx file as bytes (for a download button), identical to what export_comps saves."""
    buf = io.BytesIO()
    build_workbook(result, selection, failures, as_of, peer_set, alternatives, comparability,
                   weights=weights).save(buf)
    return buf.getvalue()


def export_comps(result: CompsResult, path: Path | str | None = None, selection: PeerSelection | None = None,
                 failures: dict[str, str] | None = None, as_of: date | None = None,
                 peer_set: PeerSetOption | None = None, alternatives: tuple[PeerSetOption, ...] = (),
                 comparability: ComparabilityCheck | None = None, *,
                 weights: dict[str, float] | None = None) -> Path:
    """Write the comps workbook and return its path."""
    path = Path(path) if path is not None else OUTPUT_DIR / default_filename(result, as_of)
    path.parent.mkdir(parents=True, exist_ok=True)
    build_workbook(result, selection, failures, as_of, peer_set, alternatives, comparability,
                   weights=weights).save(path)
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
