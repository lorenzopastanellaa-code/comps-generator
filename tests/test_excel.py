"""Excel export: structure, IB formatting, and LIVE formulas that tie out to the Python calc.

The workbook is recalculated with `formulas` (a pure-Python Excel engine), so the tests check
the numbers Excel will show, not just that formulas exist.
"""

import math
import warnings
from datetime import date

import pytest
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from comps.calc.multiples import MULTIPLE_SPECS, CompsConfig, build_comps
from comps.data.fx import FxQuote, convert_company
from comps import style as S
from comps.output.excel import CP, EVB, IN, MULT_COLS, export_comps
from tests.conftest import make_company

formulas = pytest.importorskip("formulas")
warnings.filterwarnings("ignore", module="formulas")


class StubFx:
    name = "stub"

    def rate(self, base, quote, as_of):
        return FxQuote(base, quote, {"EUR": 1.10, "JPY": 0.0065}.get(base, 1.0), as_of, "stub")


def usd(c):
    return convert_company(c, "USD", date(2026, 12, 11), StubFx())


def sample_result(config=None):
    peers = [
        usd(make_company("AAA")),                                                    # EV/EBITDA 5.0x
        usd(make_company("BBB", ebitda_ltm=125.0, net_income_ltm=-10.0)),             # 10.0x, P/E NM
        usd(make_company("CCC", price_currency="EUR", financial_currency="EUR", estimates_currency="EUR",
                         ebitda_ltm=100.0, total_debt=None, lease_liabilities=None)),  # EUR, missing debt
        usd(make_company("DDD", ebitda_ltm=-20.0)),                                   # negative EBITDA -> NM
        usd(make_company("EEE", ebitda_ltm=5.0)),                                     # 250x -> outlier
        usd(make_company("FFF", price_currency="JPY", financial_currency="JPY", estimates_currency="JPY",
                         price=1500.0, market_cap=150000.0, total_debt=30000.0, lease_liabilities=0.0,
                         cash=10000.0, minority_interest=0.0, preferred_equity=0.0,
                         revenue_ltm=200000.0, ebitda_ltm=20000.0, ebit_ltm=12000.0, net_income_ltm=9000.0,
                         revenue_ntm=210000.0, net_income_ntm=9500.0, eps_ntm=95.0)),
    ]
    target = usd(make_company("TGT", price_currency="EUR", financial_currency="EUR", estimates_currency="EUR",
                              ebitda_ltm=200.0, warnings=("Total debt exceeds market cap: captive finance",)))
    return build_comps(peers, target, config)


class Book:
    """Recalculated workbook: value(sheet, ref) and recalculation with changed inputs."""

    def __init__(self, path):
        self.path = path
        self.name = path.name
        self.model = formulas.ExcelModel().loads(str(path)).finish()
        self.sol = self.model.calculate()
        self.wb = load_workbook(path)

    def key(self, sheet, ref):
        return f"'[{self.name}]{sheet.upper()}'!{ref}"

    def value(self, sheet, ref, sol=None):
        sol = sol or self.sol
        k = self.key(sheet, ref)
        if k not in sol:
            return self.wb[sheet][ref].value
        v = sol[k].value
        return v[0, 0] if hasattr(v, "shape") else v

    def recalc(self, changes: dict[tuple[str, str], float]):
        return self.model.calculate(inputs={self.key(s, r): v for (s, r), v in changes.items()})

    def rows(self, sheet="Comps", col="B"):
        out = {}
        for r in range(1, self.wb[sheet].max_row + 1):
            v = self.wb[sheet][f"{col}{r}"].value
            if v is not None:
                out.setdefault(v, []).append(r)
        return out


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    res = sample_result()
    path = export_comps(res, tmp_path_factory.mktemp("xl") / "comps.xlsx", as_of=date(2026, 12, 11))
    return res, Book(path)


def close(a, b):
    return isinstance(a, (int, float)) and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


# --- helpers ----------------------------------------------------------------------------------------

CD = "Company Data"
IV = "Implied Valuation"


def comps_row(book, ticker):
    return book.rows("Comps", "B")[ticker][0]


def input_row(book, ticker):
    return book.rows(CD, "B")[ticker][0]


def evb_row(book, ticker):
    ir = input_row(book, ticker)
    return book.rows(CD, "B")[f"={IN['ticker']}{ir}"][0]


def label_row(book, label, sheet="Comps"):
    return book.rows(sheet, "A")[label][0]


def all_text(ws):
    return " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)


# --- structure & conventions ----------------------------------------------------------------------

def test_sheets_and_header_block(built):
    res, book = built
    assert book.wb.sheetnames == ["Comps", "Implied Valuation", "Company Data", "Notes"]
    ws = book.wb["Comps"]
    assert ws["A1"].value == "TGT Corp (TGT)" and "A1:B1" in {str(r) for r in ws.merged_cells.ranges}
    assert ws["A3"].value == "Market data as of 11-Dec-2026"
    assert ws["A4"].value == "Reporting currency: USD (in millions)"


def test_no_text_spills_across_the_frozen_columns(built):
    """Text left of the freeze line must fit in A:B, or it gets cut when scrolling right."""
    _, book = built
    ws = book.wb["Comps"]
    merged = {r.min_row for r in ws.merged_cells.ranges if r.min_col == 1}
    for r in range(1, ws.max_row + 1):
        v = ws[f"A{r}"].value
        if isinstance(v, str) and not v.startswith("=") and ws[f"B{r}"].value is None and r not in merged:
            assert len(v) <= 45, (r, v)
    for r in range(1, ws.max_row + 1):                    # long text lives in wrapped cells
        v = ws[f"C{r}"].value
        if isinstance(v, str) and len(v) > 40:
            assert ws[f"C{r}"].alignment.wrap_text, (r, v)


def test_group_headers_merged_and_styled(built):
    _, book = built
    ws = book.wb["Comps"]
    merged = {str(r) for r in ws.merged_cells.ranges}
    for label, rng in [("Market Data", "C5:F5"), ("Financials", "G5:K5"), ("EV / Revenue", "L5:M5"),
                       ("EV / EBITDA", "N5:O5"), ("EV / EBIT", "P5:Q5"), ("P / E", "R5:S5")]:
        assert rng in merged
        assert ws[rng.split(":")[0]].value == label
    head = ws["L6"]
    assert head.fill.fgColor.rgb.endswith(S.NAVY) and head.font.bold and head.font.color.rgb.endswith(S.WHITE)


def test_sheet_setup(built):
    _, book = built
    ws = book.wb["Comps"]
    assert ws.sheet_view.showGridLines is False
    assert ws.freeze_panes == "C7"
    assert ws.page_setup.orientation == "landscape"
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    assert ws.print_title_rows == "$5:$6"
    assert ws["A7"].font.name == "Arial" and ws["A7"].font.sz == 10
    for name in book.wb.sheetnames:
        assert book.wb[name].sheet_view.showGridLines is False


def test_blue_inputs_black_formulas(built):
    _, book = built
    cd = book.wb[CD]
    r = input_row(book, "AAA")
    for key in ("price", "debt", "rev_ltm", "fx_fin"):
        assert cd[f"{IN[key]}{r}"].font.color.rgb.endswith(S.INPUT_BLUE)
    assert cd["C5"].font.color.rgb.endswith(S.INPUT_BLUE)          # lease switch
    assert cd["C7"].font.color.rgb.endswith(S.INPUT_BLUE)          # EV/EBITDA cap
    for ws in book.wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    color = cell.font.color.rgb if cell.font.color is not None else "FF000000"
                    assert not str(color).endswith(S.INPUT_BLUE), f"formula in blue at {ws.title}!{cell.coordinate}"


def test_multiples_are_formulas(built):
    _, book = built
    ws = book.wb["Comps"]
    r = comps_row(book, "AAA")
    for col in MULT_COLS:
        assert str(ws[f"{col}{r}"].value).startswith("=IF(")
        assert ws[f"{col}{r}"].number_format.startswith('0.0"x"')
        assert ws[f"{col}{r}"].alignment.horizontal == "right"
    e = evb_row(book, "AAA")
    ev = EVB["ev"]
    formula = book.wb[CD][f"{ev}{e}"].value
    assert f"SUM({EVB['mcap']}{e}:{EVB['mi']}{e})-{EVB['cash']}{e}" in formula
    assert f"ISNUMBER({EVB['debt']}{e})" in formula
    assert "(#,##0.0)" in ws[f"{CP['ev']}{r}"].number_format                # negatives in brackets


def test_stats_and_target_rows(built):
    _, book = built
    ws = book.wb["Comps"]
    peer_last = max(comps_row(book, t) for t in ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF"))
    max_row, med_row, min_row = (label_row(book, x) for x in ("Max", "Median", "Min"))
    assert max_row == peer_last + 1 and min_row == max_row + 5
    for r in (max_row, med_row, min_row):
        assert ws[f"A{r}"].font.bold and ws[f"L{r}"].fill.fgColor.rgb.endswith(S.STATS_FILL)
    assert ws[f"L{max_row}"].border.top.style == "thin"
    t = comps_row(book, "TGT")
    assert t > min_row + 1                                                   # separated below
    assert ws[f"L{t}"].fill.fgColor.rgb.endswith(S.TARGET_FILL)


def test_legend_and_notes(built):
    _, book = built
    text = all_text(book.wb["Comps"])
    for phrase in ("Legend", "Blue font: hardcoded input", "DISCOUNT to the peer median", "PREMIUM to the peer",
                   "Amber with *", "Not meaningful", "captive finance"):
        assert phrase in text
    notes = all_text(book.wb["Notes"])
    for phrase in ("Sources", "Yahoo Finance", "Enterprise value (EV) =", "FX rates used", "Data dates"):
        assert phrase in notes


def test_conditional_formatting_rules(built):
    _, book = built
    ws = book.wb["Comps"]
    t = comps_row(book, "TGT")
    rules = {str(rng.sqref): [r for r in rng.rules] for rng in ws.conditional_formatting}
    # target vs median: two rules (discount green / premium red) on every multiple of the target row
    for col in MULT_COLS:
        rs = rules[f"{col}{t}"]
        assert len(rs) == 2 and any("<" in r.formula[0] for r in rs) and any(">" in r.formula[0] for r in rs)
    # outlier rule references the editable cap on Company Data and adds the "*" marker
    n = CP["ev_ebitda_ltm"]
    outlier = [r for k, v in rules.items() if k.startswith(n) and ":" in k for r in v]
    assert any("'Company Data'!$C$7" in r.formula[0] and r.dxf.numFmt.formatCode.startswith('0.0"x*"')
               for r in outlier)
    nm = [r for v in rules.values() for r in v if r.formula == ['"NM"']]
    assert nm and nm[0].dxf.font.i and nm[0].dxf.font.color.rgb.endswith(S.NM_GREY)


def test_premium_discount_row(built):
    res, book = built
    ws = book.wb["Comps"]
    t, p, med = comps_row(book, "TGT"), label_row(book, "Premium / (discount) to peer median"), label_row(book, "Median")
    assert p == t + 1
    for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
        tv, mv, got = (book.value("Comps", f"{col}{r}") for r in (t, med, p))
        if isinstance(tv, str) or isinstance(mv, str):
            assert got == "NM"
        else:
            assert close(got, tv / mv - 1)
    rules = {str(rng.sqref): list(rng.rules) for rng in ws.conditional_formatting}
    for col in MULT_COLS:
        rs = rules[f"{col}{p}"]
        fills = {r.dxf.fill.fgColor.rgb[-6:] for r in rs}
        assert fills == {S.POSITIVE_FILL, S.NEGATIVE_FILL}


def test_football_field_chart(built):
    res, book = built
    ws = book.wb[IV]
    assert len(ws._charts) == 1
    ch = ws._charts[0]
    # one bar per multiple with a valid implied value + the current-price line
    assert len(ch.series) == sum(1 for s in MULTIPLE_SPECS if res.implied[s.key].mid is not None) + 1


# --- numbers tie out to the Python calc ---------------------------------------------------------

def test_no_formula_errors(built):
    _, book = built
    bad = []
    for k, cell in book.sol.items():
        v = getattr(cell, "value", None)
        vals = v.flat if hasattr(v, "flat") else [v]
        bad += [k for x in vals if isinstance(x, str) and x.startswith("#")]
    assert not bad


def test_ev_and_multiples_match_python(built):
    res, book = built
    for cc in list(res.peers) + [res.target]:
        r = comps_row(book, cc.ticker)
        ev = book.value("Comps", f"{CP['ev']}{r}")
        assert ev == "NM" if cc.bridge.enterprise_value is None else close(ev, cc.bridge.enterprise_value / 1e6)
        assert close(book.value("Comps", f"{CP['equity']}{r}"), cc.bridge.market_cap / 1e6), cc.ticker
        for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
            got, m = book.value("Comps", f"{col}{r}"), cc.multiples[spec.key]
            assert (got == "NM") if m.is_nm else close(got, m.value), (cc.ticker, spec.key, got, m)


def test_growth_and_margin(built):
    res, book = built
    for cc in res.peers:
        c, r = cc.company, comps_row(book, cc.ticker)
        g, m = book.value("Comps", f"{CP['growth']}{r}"), book.value("Comps", f"{CP['margin']}{r}")
        assert close(g, c.revenue_ntm / c.revenue_ltm - 1)
        assert close(m, c.ebitda_ltm / c.revenue_ltm)


def test_stats_match_python_and_exclude_nm_and_outliers(built):
    res, book = built
    for label, attr in [("Max", "max"), ("75th percentile", "p75"), ("Mean", "mean"), ("Median", "median"),
                        ("25th percentile", "p25"), ("Min", "min")]:
        r = label_row(book, label)
        for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
            exp = res.stats[spec.key].get(attr)
            got = book.value("Comps", f"{col}{r}")
            assert (got == "NM") if exp is None else close(got, exp), (label, spec.key, got, exp)
    # EV/EBITDA LTM: AAA 5x, BBB 10x, FFF valid; CCC, DDD NM; EEE 250x outlier -> 3 in stats
    n_row = label_row(book, "Peers in statistics")
    assert book.value("Comps", f"{CP['ev_ebitda_ltm']}{n_row}") == 3 == res.stats["ev_ebitda_ltm"].n


def test_implied_prices_match_python(built):
    res, book = built
    for spec in MULTIPLE_SPECS:
        r = label_row(book, spec.label, IV)
        iv = res.implied[spec.key]
        for col, attr in (("I", "low"), ("J", "mid"), ("K", "high")):
            exp = getattr(iv, attr)
            got = book.value(IV, f"{col}{r}")
            assert (got == "NM") if exp is None else close(got, exp.share_price_local), (spec.key, attr)


# --- live recalculation -------------------------------------------------------------------------------

def test_changing_an_input_flows_through(built):
    res, book = built
    r, ir = comps_row(book, "AAA"), input_row(book, "AAA")
    med = label_row(book, "Median")
    ev_col, mult_col = CP["ev"], CP["ev_ebitda_ltm"]
    before_ev = book.value("Comps", f"{ev_col}{r}")
    before_median = book.value("Comps", f"{mult_col}{med}")
    price = book.wb[CD][f"{IN['price']}{ir}"].value
    sol = book.recalc({(CD, f"{IN['price']}{ir}"): price * 2})                       # double AAA's price
    assert close(book.value("Comps", f"{ev_col}{r}", sol), before_ev + 1000 / 1e6)    # market cap +1,000
    assert close(book.value("Comps", f"{mult_col}{r}", sol), (before_ev + 1000 / 1e6) / (250 / 1e6))
    assert book.value("Comps", f"{mult_col}{med}", sol) != before_median              # stats move
    t = label_row(book, "EV / LTM EBITDA", IV)
    assert book.value(IV, f"D{t}", sol) == book.value("Comps", f"{mult_col}{med}", sol)  # implied follows


def test_lease_switch_and_outlier_cap_are_live(built):
    res, book = built
    r = comps_row(book, "AAA")
    sol = book.recalc({(CD, "C5"): 0})                                                # exclude leases
    assert close(book.value("Comps", f"{CP['ev']}{r}", sol), (1250 - 50) / 1e6)
    n_row = label_row(book, "Peers in statistics")
    sol = book.recalc({(CD, "C7"): 1000})                                             # raise EV/EBITDA cap
    assert book.value("Comps", f"{CP['ev_ebitda_ltm']}{n_row}", sol) == 4             # 250x peer now counted


def test_negative_ebitda_shows_nm_and_missing_debt_is_unavailable(built):
    _, book = built
    assert book.value("Comps", f"{CP['ev_ebitda_ltm']}{comps_row(book, 'DDD')}") == "NM"
    assert book.value("Comps", f"{CP['pe_ltm']}{comps_row(book, 'BBB')}") == "NM"     # negative net income
    assert book.value(CD, f"{EVB['debt']}{evb_row(book, 'CCC')}") == "n/a"


def test_currency_columns_and_fx(built):
    _, book = built
    ws = book.wb["Comps"]
    assert ws[f"{CP['ccy']}{comps_row(book, 'CCC')}"].value == "EUR"
    assert close(book.value(CD, f"{EVB['fx']}{evb_row(book, 'CCC')}"), 1.10)
    assert close(book.value(CD, f"{EVB['fx']}{evb_row(book, 'FFF')}"), 0.0065)
    # JPY company: EV in USD m = (150,000 + 30,000 - 10,000) x 0.0065 / 1e6
    assert close(book.value("Comps", f"{CP['ev']}{comps_row(book, 'FFF')}"), 170000 * 0.0065 / 1e6)
    # share price shown in local currency
    assert close(book.value("Comps", f"{CP['price']}{comps_row(book, 'FFF')}"), 1500.0)


def test_exclude_leases_config_sets_switch(tmp_path):
    path = export_comps(sample_result(CompsConfig(include_leases=False)), tmp_path / "x.xlsx")
    assert load_workbook(path)[CD]["C5"].value == 0


def test_default_path_in_output_folder(tmp_path, monkeypatch):
    import comps.output.excel as xl
    monkeypatch.setattr(xl, "OUTPUT_DIR", tmp_path)
    path = export_comps(sample_result())
    assert path.parent == tmp_path and path.name == "TGT_comps_2026-12-11.xlsx"


# --- Phase 9A: hidden helpers, all-NM columns, named cells, sanity banner, captive finance, widths -----------

def _hidden_columns(ws):
    from openpyxl.utils import get_column_letter as gl
    out = set()
    for dim in ws.column_dimensions.values():
        if dim.hidden and dim.min and dim.max:
            out |= {gl(i) for i in range(dim.min, dim.max + 1)}
    return out


def test_helper_and_all_nm_columns_hidden(built):
    from comps.output.excel import HELPER_COLS, HELPER_FLAG

    _, book = built
    ws = book.wb["Comps"]
    hidden = _hidden_columns(ws)
    assert set(HELPER_COLS) | {HELPER_FLAG} <= hidden                     # statistics basis grouped + hidden
    assert ws.column_dimensions[HELPER_COLS[0]].outline_level == 1
    # no peer has NTM EBITDA / EBIT consensus -> both columns hidden, with a note
    assert {CP["ev_ebitda_ntm"], CP["ev_ebit_ntm"]} <= hidden
    assert CP["ev_ebitda_ltm"] not in hidden
    assert "NM for every peer" in all_text(ws)
    iv = book.wb[IV]
    assert iv.row_dimensions[label_row(book, "EV / NTM EBIT", IV)].hidden


def test_named_bridge_cells(built):
    res, book = built
    names = book.wb.defined_names
    assert {"NetDebt", "SharesOut", "FX"} <= set(names)
    ref = names["NetDebt"].attr_text
    assert ref.startswith("'Implied Valuation'!$D$")
    cell = ref.split("!")[1].replace("$", "")
    assert close(book.value(IV, cell), res.target.bridge.equity_to_ev_bridge / 1e6)
    r = label_row(book, "EV / LTM EBITDA", IV)
    assert "NetDebt" in book.wb[IV][f"J{r}"].value and "SharesOut" in book.wb[IV][f"J{r}"].value


def test_sanity_banner_is_live(built):
    res, book = built
    assert book.value(IV, "A3") in ("", None) or "WARNING" in book.value(IV, "A3")
    assert ("WARNING" in str(book.value(IV, "A3"))) == res.sanity.triggered
    # Raise the target's share price x5 on Company Data: implied value is now far below the market price
    ir = input_row(book, "TGT")
    price = book.wb[CD][f"{IN['price']}{ir}"].value
    sol = book.recalc({(CD, f"{IN['price']}{ir}"): price * 5})
    assert "WARNING: peer set may not be comparable" in book.value(IV, "A3", sol)
    assert "below the market price" in book.value(IV, "A3", sol)


def test_captive_flag_is_a_live_input(tmp_path):
    cfg = CompsConfig(ev_stats_exclusions={"BBB": "BBB Finance"})
    res = sample_result(cfg)
    book = Book(export_comps(res, tmp_path / "cap.xlsx", as_of=date(2026, 12, 11)))
    ir = input_row(book, "BBB")
    assert book.wb[CD][f"{IN['captive']}{ir}"].value == 1
    n_row = label_row(book, "Peers in statistics")
    col = CP["ev_ebitda_ltm"]
    assert book.value("Comps", f"{col}{n_row}") == 2 == res.stats["ev_ebitda_ltm"].n   # BBB out
    assert book.value("Comps", f"{CP['pe_ntm']}{n_row}") == res.stats["pe_ntm"].n       # P/E unaffected
    for label, attr in (("Median", "median"), ("Mean", "mean")):
        assert close(book.value("Comps", f"{col}{label_row(book, label)}"), res.stats["ev_ebitda_ltm"].get(attr))
    sol = book.recalc({(CD, f"{IN['captive']}{ir}"): 0})                               # switch it back on
    assert book.value("Comps", f"{col}{n_row}", sol) == 3
    assert "(a)" in book.wb["Comps"][f"A{comps_row(book, 'BBB')}"].value or "†" in all_text(book.wb["Comps"])


# Companies quoted in currencies with large nominal values: KRW, JPY and IDR.
class WideFx:
    name = "stub"

    def rate(self, base, quote, as_of):
        return FxQuote(base, quote, {"KRW": 0.00072, "JPY": 0.0065, "IDR": 0.000062}.get(base, 1.0), as_of, "stub")


def _big(ticker, ccy, price, shares, scale):
    m = price * shares
    return convert_company(make_company(
        ticker, name=f"{ticker} Heavy Industries Holdings Co., Ltd.", price_currency=ccy, financial_currency=ccy,
        estimates_currency=ccy, price=price, shares_outstanding=shares, market_cap=m, provider_market_cap=m,
        total_debt=0.3 * m, lease_liabilities=0.01 * m, cash=0.1 * m, minority_interest=0.02 * m,
        preferred_equity=0.0, revenue_ltm=scale, ebitda_ltm=0.15 * scale, ebit_ltm=0.1 * scale,
        net_income_ltm=0.06 * scale, revenue_ntm=1.05 * scale, net_income_ntm=0.065 * scale, eps_ntm=1.0),
        "USD", date(2026, 12, 11), WideFx())


def test_no_column_narrower_than_its_widest_value(tmp_path):
    """Recalculate the workbook and check every visible, unwrapped cell fits its column (no '####')."""
    from comps.calc.multiples import build_comps
    from comps.output.excel import shown_length

    peers = [_big("005930.KS", "KRW", 254_000.0, 6.0e9, 3.1e14), _big("7203.T", "JPY", 3_250.0, 1.5e10, 4.8e13),
             _big("BBCA.JK", "IDR", 9_875.0, 1.2e11, 1.1e14), _big("VERYLONGTICKER.NS", "USD", 12.5, 2e9, 3e10)]
    res = build_comps(peers, _big("000660.KS", "KRW", 228_500.0, 7.3e8, 6.6e13))
    book = Book(export_comps(res, tmp_path / "wide.xlsx", as_of=date(2026, 12, 11)))
    problems = []
    for ws in book.wb.worksheets:
        hidden = _hidden_columns(ws)
        merged = {c for rng in ws.merged_cells.ranges for row in ws[rng.coord] for c in [x.coordinate for x in row]}
        for row in ws.iter_rows():
            for cell in row:
                if not hasattr(cell, "column_letter"):
                    continue                           # inside a merged range
                col = cell.column_letter
                if (cell.value is None or col in hidden or cell.coordinate in merged
                        or (cell.alignment and cell.alignment.wrap_text) or ws.row_dimensions[cell.row].hidden):
                    continue
                value = book.value(ws.title, cell.coordinate)
                if isinstance(value, str):
                    right = ws.cell(row=cell.row, column=cell.column + 1).value
                    if right is None or value.startswith("="):
                        continue                       # text may overflow into an empty neighbour
                    need = len(value)
                elif isinstance(value, (int, float)):
                    need = shown_length(value, cell.number_format)
                else:
                    continue
                width = ws.column_dimensions[col].width or 8.43
                if width < need:
                    problems.append(f"{ws.title}!{cell.coordinate}: needs {need}, width {width} ({value!r})")
    assert not problems, "\n".join(problems)


# --- comparability verdict, peer sets (D-058) ------------------------------------------------------------

from comps.calc.comparability import (  # noqa: E402
    CAUTION,
    OK,
    POOR,
    ComparabilityCheck,
    ComparabilityConfig,
    Finding,
    assess_comps,
)
from comps.output.excel import build_workbook, workbook_bytes  # noqa: E402
from comps.peers.alternatives import auto_option, build_alternatives  # noqa: E402
from tests.test_alternatives import make_selection, universe_rows  # noqa: E402

HEADLINES = {OK: "The peer set looks comparable to the target on the measures checked."}


def _check(level, *texts):
    findings = tuple(Finding("margin", "EBITDA margin", 0.4, 0.1, 30.0, level, t) for t in texts)
    return ComparabilityCheck(level, findings, ("revenue growth (no NTM revenue estimate)",) if texts else ())


def _text(book, sheet):
    return " ".join(str(c.value) for row in book.wb[sheet].iter_rows() for c in row if c.value)


def _no_errors(book):
    for k, cell in book.sol.items():
        v = getattr(cell, "value", None)
        vals = v.flat if hasattr(v, "flat") else [v]
        assert not [x for x in vals if isinstance(x, str) and x.startswith("#")], k


@pytest.fixture(scope="module")
def sets():
    sel = make_selection(universe_rows())
    auto = auto_option(sel, 10)
    return sel, auto, tuple(build_alternatives(sel, 10))


def _set_result(option):
    peers = [usd(make_company(tk)) for tk in option.tickers]
    return build_comps(peers, usd(make_company("TGT", ebitda_ltm=200.0)))


@pytest.mark.parametrize("level,fill,font", [(OK, S.STATS_FILL, S.BLACK), (CAUTION, S.OUTLIER, S.BLACK),
                                             (POOR, S.NEGATIVE_FILL, S.NEGATIVE)])
def test_comps_sheet_shows_the_comparability_line_for_each_level(tmp_path, level, fill, font):
    res = sample_result()
    check = _check(level, "EBITDA margin 40% vs peer median 10%: 30 points higher") if level != OK else _check(OK)
    book = Book(export_comps(res, tmp_path / f"{level}.xlsx", as_of=date(2026, 12, 11), comparability=check))
    ws = book.wb["Comps"]
    assert ws["C1"].value == f"Comparability check: {level.upper()} — {check.headline}"
    assert "C1:S1" in {str(r) for r in ws.merged_cells.ranges}
    assert ws["C1"].fill.fgColor.rgb.endswith(fill) and ws["C1"].font.bold and ws["C1"].font.color.rgb.endswith(font)
    assert ws["C1"].alignment.wrap_text and ws.row_dimensions[1].height >= 22
    # the table layout, frozen panes and print titles did not move
    assert ws.freeze_panes == "C7" and ws.print_title_rows == "$5:$6" and ws["A1"].value == "TGT Corp (TGT)"
    assert ws["A3"].value == "Market data as of 11-Dec-2026"
    _no_errors(book)


def test_default_call_computes_the_check_and_still_works(built, tmp_path):
    res, book = built
    check = assess_comps(res)
    assert book.wb["Comps"]["C1"].value == f"Comparability check: {check.level.upper()} — {check.headline}"
    assert "Comparability check" in _text(book, IV) and "Comparability check" in _text(book, "Notes")
    assert book.wb.sheetnames == ["Comps", "Implied Valuation", "Company Data", "Notes"]
    assert workbook_bytes(res, as_of=date(2026, 12, 11))[:2] == b"PK"
    assert build_workbook(res).sheetnames == book.wb.sheetnames


def test_implied_valuation_has_reasons_alternatives_and_the_static_note(tmp_path, sets):
    sel, auto, alts = sets
    res = sample_result()
    check = _check(POOR, "EBITDA margin 40% vs peer median 10%: 30 points higher",
                   "Revenue growth 30% vs peer median 2%: 28 points higher")
    book = Book(export_comps(res, tmp_path / "iv.xlsx", as_of=date(2026, 12, 11), peer_set=auto,
                             alternatives=alts, comparability=check))
    text = _text(book, IV)
    assert f"Comparability check: POOR — {check.headline}" in text
    for f in check.findings:
        assert f"- {f.text.rstrip('.')}." in text
    assert "Not measurable: revenue growth (no NTM revenue estimate)." in text
    assert alts and all(f"{o.label}: {o.how}" in text for o in alts)
    assert f"Peer set: {auto.label} — {auto.how}" in text
    assert "assessed when the file was exported" in text and "implied-price check above is live" in text
    # an OK verdict has no reason lines
    ok = Book(export_comps(res, tmp_path / "iv_ok.xlsx", as_of=date(2026, 12, 11), comparability=_check(OK)))
    assert "Comparability check: OK" in _text(ok, IV) and "- EBITDA" not in _text(ok, IV)
    _no_errors(book)
    _no_errors(ok)


def test_live_sanity_banner_survives_the_new_block(tmp_path):
    res = sample_result()
    book = Book(export_comps(res, tmp_path / "live.xlsx", as_of=date(2026, 12, 11), comparability=_check(POOR, "x")))
    ir = input_row(book, "TGT")
    price = book.wb[CD][f"{IN['price']}{ir}"].value
    sol = book.recalc({(CD, f"{IN['price']}{ir}"): price * 5})
    assert "WARNING: peer set may not be comparable" in book.value(IV, "A3", sol)
    assert "Sanity check" in _text(book, IV)


def test_notes_define_the_check_with_thresholds_from_the_config(built):
    res, book = built
    cfg = ComparabilityConfig()
    text = _text(book, "Notes")
    assert f"at least {cfg.margin_gap_pts:g} percentage points" in text
    assert f"by at least {cfg.growth_gap_pts:g} points" in text
    assert f"at least {cfg.valuation_ratio:g}x the peer median" in text
    assert f"the target at {cfg.valuation_ratio_extreme:g}x the peer median or more" in text
    assert f"at least {cfg.min_obs} peers" in text and f"fewer than {cfg.min_peers} peers" in text
    assert f"{res.config.sanity_threshold:.0%} from the market price" in text
    assert "D-058" in text


def test_peer_selection_shows_the_set_label_how_and_the_other_sets(tmp_path, sets):
    sel, auto, alts = sets
    alt = alts[0]
    res = _set_result(alt)
    others = tuple([auto, *alts[1:]])
    book = Book(export_comps(res, tmp_path / "ps.xlsx", selection=sel, as_of=date(2026, 12, 11),
                             peer_set=alt, alternatives=others))
    ws = book.wb["Peer Selection"]
    assert ws["A3"].value.startswith(f"Peer set: {alt.label} — {alt.how}")
    text = _text(book, "Peer Selection")
    for o in others:
        assert f"{o.label}: {o.how}" in text
    assert f"{alt.label}: {alt.how} (" not in text                    # the set in use is not listed as "other"
    # the 'In comps' column is truthful: Yes exactly for the tickers of the comps table, shaded blue
    head = next(r for r in range(1, ws.max_row + 1) if ws[f"A{r}"].value == "Ticker")
    in_col = next(c.column_letter for c in ws[head] if c.value == "In comps")
    yes = {ws[f"A{r}"].value for r in range(head + 1, ws.max_row + 1) if ws[f"{in_col}{r}"].value == "Yes"}
    assert yes == set(alt.tickers) == {p.ticker for p in res.peers}
    assert all(ws[f"A{r}"].fill.fgColor.rgb.endswith(S.TARGET_FILL)
               for r in range(head + 1, ws.max_row + 1) if ws[f"A{r}"].value in yes)
    _no_errors(book)


def test_peer_selection_without_a_named_set_says_custom_list(tmp_path, sets):
    sel, auto, alts = sets
    res = _set_result(auto)
    book = Book(export_comps(res, tmp_path / "custom.xlsx", selection=sel, as_of=date(2026, 12, 11)))
    assert book.wb["Peer Selection"]["A3"].value.startswith("Peer set: custom list (edited by hand)")
    assert "Other peer sets" not in _text(book, "Peer Selection")


def test_new_text_fits_and_no_hash_marks(tmp_path, sets):
    """Long reasons and set descriptions sit in merged, wrapped rows tall enough for every line."""
    sel, auto, alts = sets
    long = "EBITDA margin 40% vs peer median 10%: 30 points higher and this sentence is long " * 3
    check = _check(POOR, long, long)
    book = Book(export_comps(_set_result(auto), tmp_path / "fit.xlsx", selection=sel, as_of=date(2026, 12, 11),
                             peer_set=auto, alternatives=alts, comparability=check))
    for name in ("Implied Valuation", "Peer Selection", "Comps", "Notes"):
        ws = book.wb[name]
        merged = {rng.min_row: rng for rng in ws.merged_cells.ranges if rng.min_row == rng.max_row}
        for row in range(1, ws.max_row + 1):
            v = ws.cell(row=row, column=1 if name != "Comps" else 3).value
            if row in merged and isinstance(v, str) and len(v) > 100:
                rng = merged[row]
                width = sum(ws.column_dimensions[get_column_letter(c)].width or 8.43
                            for c in range(rng.min_col, rng.max_col + 1))
                lines = math.ceil(len(v) / (width * 1.3))            # generous: 1.3 characters per width unit
                assert (ws.row_dimensions[row].height or 15) >= lines * 10, (name, row)
    _no_errors(book)
    for name in book.wb.sheetnames:
        assert "####" not in _text(book, name)


# --- header describes the peer set actually used; Notes state the after-build rule --------------------------

def _header(book):
    return book.wb["Comps"]["C2"].value


def test_comps_header_describes_the_peer_set_actually_used(tmp_path, sets):
    sel, auto, alts = sets
    alt = alts[0]
    when = date(2026, 12, 11)
    h_auto = _header(Book(export_comps(_set_result(auto), tmp_path / "a.xlsx", selection=sel, as_of=when,
                                       peer_set=auto, alternatives=alts)))
    assert h_auto.startswith("Peers: ") and "screened (ranked on" in h_auto
    res = _set_result(alt)
    h_alt = _header(Book(export_comps(res, tmp_path / "b.xlsx", selection=sel, as_of=when, peer_set=alt,
                                      alternatives=(auto,))))
    assert f'the "{alt.label}" set' in h_alt and alt.how.rstrip(".") in h_alt
    assert f"{len(res.peers)} peers" in h_alt and "screened (ranked on" not in h_alt
    h_custom = _header(Book(export_comps(_set_result(auto), tmp_path / "c.xlsx", selection=sel, as_of=when)))
    assert "custom list (edited by hand)" in h_custom and "screened (ranked on" not in h_custom


def test_comps_header_fits_for_every_peer_set(tmp_path, sets):
    sel, auto, alts = sets
    for name, opt in [("auto", auto), *[(o.key, o) for o in alts], ("custom", None)]:
        res = _set_result(opt or auto)
        book = Book(export_comps(res, tmp_path / f"{name}.xlsx", selection=sel, as_of=date(2026, 12, 11),
                                 peer_set=opt))
        ws = book.wb["Comps"]
        v = ws["C2"].value
        rng = next(r for r in ws.merged_cells.ranges if r.min_row == 2 and r.min_col == 3)
        width = sum(ws.column_dimensions[get_column_letter(c)].width or 8.43
                    for c in range(rng.min_col, rng.max_col + 1))
        assert ws["C2"].alignment.wrap_text
        height = sum(ws.row_dimensions[r].height or 15 for r in range(rng.min_row, rng.max_row + 1))
        lines = sum(math.ceil(max(len(x), 1) / (width * 1.3)) for x in v.split("\n"))
        assert height >= lines * 10, name
        for sheet in book.wb.sheetnames:
            assert "####" not in _text(book, sheet)
        _no_errors(book)


def test_other_sets_list_prints_what_the_caller_passes_including_the_automatic_one(tmp_path, sets):
    """After a hand edit (peer_set None) the caller offers the automatic list too: it must be shown."""
    sel, auto, alts = sets
    res = _set_result(auto)
    book = Book(export_comps(res, tmp_path / "edited.xlsx", selection=sel, as_of=date(2026, 12, 11),
                             peer_set=None, alternatives=(auto, *alts), comparability=_check(OK)))
    for sheet in (IV, "Peer Selection"):
        text = _text(book, sheet)
        assert f"{auto.label}: {auto.how}" in text, sheet
        assert all(f"{o.label}: {o.how}" in text for o in alts), sheet
    book2 = Book(export_comps(res, tmp_path / "auto.xlsx", selection=sel, as_of=date(2026, 12, 11),
                              peer_set=auto, alternatives=(auto, *alts), comparability=_check(OK)))
    assert f"- {auto.label}: {auto.how}" not in _text(book2, IV)


def test_notes_state_the_after_build_rule_and_the_financials_sentence(built):
    res, book = built
    cfg = ComparabilityConfig()
    text = _text(book, "Notes")
    assert ("POOR: a fundamentals gap (EBITDA margin or revenue growth) together with a valuation gap "
            "(multiples or implied price), or an extreme valuation gap alone") in text
    assert f"the target at {cfg.valuation_ratio_extreme:g}x the peer median or more" in text
    assert (f"a peer-implied share price at least {cfg.valuation_ratio_extreme:g}x away from the market price "
            f"in either direction (or an implied equity value at or below zero)") in text
    assert "CAUTION: one line of evidence alone" in text and "or too little data to judge" in text
    assert "OK: enough data and nothing flagged" in text
    assert "or a margin gap and a growth gap together, or" not in text
    assert "only CAUTION in the finished table" in text
    assert ("banks and insurers) the valuation line uses P/E only, because enterprise value is not "
            "meaningful for them") in text


# --- holding structures, NTM basis, peer-implied target price ------------------------------------------------

from comps.calc.target_price import target_price  # noqa: E402

D = date(2026, 12, 11)
STAT_LABELS = [("Max", "max"), ("75th percentile", "p75"), ("Mean", "mean"), ("Median", "median"),
               ("25th percentile", "p25"), ("Min", "min")]


def _peers(extra=()):
    plain = [usd(make_company(t, ebitda_ltm=e, net_income_ltm=n, ebit_ltm=e / 2))
             for t, e, n in (("P1", 200.0, 60.0), ("P2", 250.0, 80.0), ("P3", 300.0, 100.0),
                             ("P4", 350.0, 120.0), ("P5", 400.0, 140.0))]
    return plain + list(extra)


def _holding_peer():
    # minority interest 40% of market cap and minorities take 50% of net income -> holding structure (D-065)
    return usd(make_company("HLD", minority_interest=400.0, minority_income_share=0.5, ebitda_ltm=260.0))


def _ntm_peer():
    # NTM revenue 3x LTM revenue with no reported growth -> consensus on a different basis (D-066)
    return usd(make_company("NTM", revenue_ntm=1250.0 * 3, revenue_growth=None, ebitda_ltm=270.0))


def _target(**kw):
    return usd(make_company("TGT", ebitda_ltm=280.0, net_income_ltm=90.0, ebit_ltm=140.0, **kw))


def _stats_equal_python(book, res):
    for label, attr in STAT_LABELS:
        r = label_row(book, label)
        for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
            exp = res.stats[spec.key].get(attr)
            got = book.value("Comps", f"{col}{r}")
            assert (got == "NM") if exp is None else close(got, exp), (label, spec.key, got, exp)
    n_row = label_row(book, "Peers in statistics")
    for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
        assert book.value("Comps", f"{col}{n_row}") == res.stats[spec.key].n, spec.key


def _tp_block(book):
    """(first multiple row, blended row, current row, upside row) of the target price block."""
    ws = book.wb[IV]
    section = next(r for r in range(1, ws.max_row + 1) if ws[f"A{r}"].value == "Peer-implied target price"
                   and ws[f"A{r + 1}"].value == "Multiple")
    first = section + 2
    blended = first + len(MULTIPLE_SPECS) + 3
    assert ws[f"A{blended}"].value == "Peer-implied target price"
    return first, blended, blended + 1, blended + 2


def _tp_values(book, sol=None):
    _, b, _, _ = _tp_block(book)
    return tuple(book.value(IV, f"{c}{b}", sol) for c in "FGH")


def _cf_formats(ws, col):
    return [r.dxf.numFmt.formatCode for x in ws.conditional_formatting if str(x.sqref).startswith(col)
            for r in x.rules if r.dxf is not None and r.dxf.numFmt is not None]


def test_holding_peer_is_left_out_of_ev_statistics_live(tmp_path):
    res = build_comps(_peers([_holding_peer()]), _target())
    hld = next(p for p in res.peers if p.ticker == "HLD")
    assert hld.holding and hld.multiples["ev_ebitda_ltm"].excluded == "holding structure"
    book = Book(export_comps(res, tmp_path / "hld.xlsx", as_of=D))
    _stats_equal_python(book, res)
    ir = input_row(book, "HLD")
    assert book.wb[CD][f"{IN['captive']}{ir}"].value == 1
    n_row = label_row(book, "Peers in statistics")
    ev_col, pe_col = CP["ev_ebitda_ltm"], CP["pe_ltm"]
    assert book.value("Comps", f"{ev_col}{n_row}") == 5 and book.value("Comps", f"{pe_col}{n_row}") == 6
    assert any("†" in f for f in _cf_formats(book.wb["Comps"], ev_col))
    sol = book.recalc({(CD, f"{IN['captive']}{ir}"): 0})                  # switch the flag off: it counts again
    assert book.value("Comps", f"{ev_col}{n_row}", sol) == 6
    assert book.value("Comps", f"{pe_col}{n_row}", sol) == 6


def test_ntm_basis_peer_leaves_out_ev_ntm_only_live(tmp_path):
    res = build_comps(_peers([_ntm_peer()]), _target())
    peer = next(p for p in res.peers if p.ticker == "NTM")
    assert peer.ntm_basis and peer.multiples["ev_revenue_ntm"].excluded
    assert peer.multiples["ev_revenue_ltm"].excluded is None
    book = Book(export_comps(res, tmp_path / "ntm.xlsx", as_of=D))
    _stats_equal_python(book, res)
    ir = input_row(book, "NTM")
    cell = book.wb[CD][f"{IN['ntm_flag']}{ir}"]
    assert cell.value == 1 and cell.font.color.rgb.endswith(S.INPUT_BLUE)
    n_row = label_row(book, "Peers in statistics")
    rev_ntm, rev_ltm, pe_ntm = CP["ev_revenue_ntm"], CP["ev_revenue_ltm"], CP["pe_ntm"]
    assert book.value("Comps", f"{rev_ntm}{n_row}") == 5 and book.value("Comps", f"{rev_ltm}{n_row}") == 6
    assert book.value("Comps", f"{pe_ntm}{n_row}") == 6                  # P/E NTM still counts
    assert any("§" in f for f in _cf_formats(book.wb["Comps"], rev_ntm))
    sol = book.recalc({(CD, f"{IN['ntm_flag']}{ir}"): 0})
    assert book.value("Comps", f"{rev_ntm}{n_row}", sol) == 6


def test_target_with_ntm_basis_has_nm_ev_ntm_rows_live(tmp_path):
    res = build_comps(_peers(), _target(revenue_ntm=1250.0 * 3, revenue_growth=None))
    assert res.target.ntm_basis and res.implied["ev_revenue_ntm"].mid is None
    book = Book(export_comps(res, tmp_path / "tntm.xlsx", as_of=D))
    ir = input_row(book, "TGT")
    r = label_row(book, "EV / NTM Revenue", IV)
    assert book.value(IV, f"J{r}") == "NM" == book.value(IV, f"G{r}")
    assert isinstance(book.value(IV, f"J{label_row(book, 'EV / LTM Revenue', IV)}"), float)
    note = book.value(IV, "A14")
    assert "different basis from its accounts" in note                       # live reason under the table
    sol = book.recalc({(CD, f"{IN['ntm_flag']}{ir}"): 0})                 # flag off: the row has a price again
    assert isinstance(book.value(IV, f"J{r}", sol), float)
    assert book.value(IV, "A14", sol) in ("", None)
    _no_errors(book)


def test_target_price_block_defaults_equal_python(tmp_path):
    res = build_comps(_peers([_holding_peer(), _ntm_peer()]), _target())
    tp = target_price(res)
    assert tp.valid and len(tp.used) >= 2
    book = Book(export_comps(res, tmp_path / "tp.xlsx", as_of=D))
    low, mid, high = _tp_values(book)
    assert close(low, tp.low) and close(mid, tp.mid) and close(high, tp.high)
    first, blended, cur, up = _tp_block(book)
    ws = book.wb[IV]
    for i, spec in enumerate(MULTIPLE_SPECS):
        r = first + i
        used = spec.key in tp.weights
        assert ws[f"A{r}"].value == spec.label
        assert book.value(IV, f"D{r}") == (1 if used else 0), spec.key              # live eligibility = python
        assert close(book.value(IV, f"E{r}"), tp.weights.get(spec.key, 0.0)), spec.key
        assert ws[f"B{r}"].font.color.rgb.endswith(S.INPUT_BLUE) and ws[f"C{r}"].font.color.rgb.endswith(S.INPUT_BLUE)
        assert str(ws[f"I{r}"].value).startswith("used" if used else "left out: ")
    assert close(book.value(IV, f"G{cur}"), tp.current)
    assert close(book.value(IV, f"G{up}"), tp.upside)
    assert ws[f"G{blended}"].font.sz > ws[f"F{blended}"].font.sz
    assert "(" in ws[f"G{up}"].number_format
    text = _text(book, IV)
    assert ("Peer-implied: the price at which the target would trade on its peers' multiples. Not a forecast or a "
            "recommendation; educational, not investment advice.") in text
    assert "the median across all multiples of the price at the peer median (D-046)" in text
    assert "rescaled over the multiples actually used" in text
    _no_errors(book)


def test_target_price_custom_weights_and_live_weight_change(tmp_path):
    res = build_comps(_peers(), _target())
    w = {"ev_ebitda_ltm": 3.0, "pe_ltm": 1.0, "ev_revenue_ltm": 1.0}                  # do not add up to 1
    book = Book(export_comps(res, tmp_path / "w.xlsx", as_of=D, weights=w))
    tp = target_price(res, w)
    low, mid, high = _tp_values(book)
    assert close(low, tp.low) and close(mid, tp.mid) and close(high, tp.high)
    first, _, _, _ = _tp_block(book)
    assert close(book.wb[IV][f"B{first + 2}"].value, 0.6)                              # 3 / 5, rescaled to 100%
    # tilt the weights in Excel: the blended price follows target_price with the same weights
    new = {"ev_ebitda_ltm": 1.0, "pe_ltm": 4.0}
    changes = {(IV, f"B{first + i}"): new.get(s.key, 0.0) / 5 for i, s in enumerate(MULTIPLE_SPECS)}
    sol = book.recalc(changes)
    exp = target_price(res, new)
    got = _tp_values(book, sol)
    assert close(got[1], exp.mid) and close(got[0], exp.low) and close(got[2], exp.high)
    assert not close(got[1], tp.mid)
    # all weights zero: nothing to blend -> NM, not an error
    sol = book.recalc({(IV, f"B{first + i}"): 0.0 for i in range(len(MULTIPLE_SPECS))})
    assert _tp_values(book, sol) == ("NM", "NM", "NM")


def test_target_price_financial_target_uses_pe_only(tmp_path):
    res = build_comps(_peers(), _target(sector="Financial Services", industry="Banks - Regional"))
    tp = target_price(res)
    assert tp.financial and tp.valid
    book = Book(export_comps(res, tmp_path / "bank.xlsx", as_of=D))
    first, _, _, _ = _tp_block(book)
    ws = book.wb[IV]
    for i, spec in enumerate(MULTIPLE_SPECS):
        r = first + i
        if spec.numerator == "ev":
            assert ws[f"C{r}"].value == 0 and book.value(IV, f"D{r}") == 0
            assert "only P/E is used" in ws[f"I{r}"].value
        else:
            assert ws[f"C{r}"].value == 1
    low, mid, high = _tp_values(book)
    assert close(mid, tp.mid) and close(low, tp.low) and close(high, tp.high)
    _no_errors(book)


def test_comparability_warning_is_copied_next_to_the_target_price(tmp_path):
    res = build_comps(_peers(), _target())
    book = Book(export_comps(res, tmp_path / "cw.xlsx", as_of=D,
                             comparability=_check(POOR, "EBITDA margin 40% vs peer median 10%: 30 points higher")))
    _, _, _, up = _tp_block(book)
    assert book.wb[IV][f"A{up + 1}"].value.startswith("Comparability check: POOR")
    ok = Book(export_comps(res, tmp_path / "cok.xlsx", as_of=D, comparability=_check(OK)))
    _, _, _, up = _tp_block(ok)
    assert not str(ok.wb[IV][f"A{up + 1}"].value).startswith("Comparability check")


def test_legend_and_notes_explain_the_dagger_and_the_section_sign(built):
    _, book = built
    legend = all_text(book.wb["Comps"])
    assert "† EV multiple left out of the statistics: captive finance arm or holding structure" in legend
    assert ("§ EV / NTM multiple left out of the statistics: next-twelve-month consensus revenue is outside "
            "0.7x–1.5x of last-twelve-month revenue (the band is widened by the company's own latest reported "
            "growth), so the estimate is on a different basis from the accounts (D-066)") in legend
    assert "‡ Curated peer" in legend                                    # the curated-peer sign is untouched
    notes = all_text(book.wb["Notes"])
    assert "§ EV / NTM multiple left out" in notes and "(D-066)" in notes
    assert "† EV multiple left out" in notes and "D-065" in notes
    assert "Peer-implied target price (D-067)" in notes
    assert "educational, not investment advice" in notes
    assert "For a bank or insurer only P/E is used" in notes
