"""Excel export: structure, IB formatting, and LIVE formulas that tie out to the Python calc.

The workbook is recalculated with `formulas` (a pure-Python Excel engine), so the tests check
the numbers Excel will show, not just that formulas exist.
"""

import math
import warnings
from datetime import date

import pytest
from openpyxl import load_workbook

from comps.calc.multiples import MULTIPLE_SPECS, CompsConfig, build_comps
from comps.data.fx import FxQuote, convert_company
from comps.output.excel import IN, MULT_COLS, export_comps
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


# --- structure & conventions ----------------------------------------------------------------------

def test_sheets_and_header(built):
    res, book = built
    assert book.wb.sheetnames == ["Comps", "Inputs"]
    ws = book.wb["Comps"]
    assert "TGT Corp (TGT)" in ws["A1"].value and "Trading Comparables" in ws["A1"].value
    assert "USD in millions" in ws["A2"].value and "11-Dec-2026" in ws["A2"].value


def test_blue_inputs_black_formulas(built):
    _, book = built
    inputs = book.wb["Inputs"]
    r = book.rows("Inputs", "A")["AAA"][0]
    assert inputs[f"{IN['price']}{r}"].font.color.rgb.endswith("0000FF")
    assert inputs[f"{IN['debt']}{r}"].font.color.rgb.endswith("0000FF")
    comps = book.wb["Comps"]
    for row in range(1, comps.max_row + 1):
        for cell in comps[row]:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                color = cell.font.color.rgb if cell.font.color is not None else "FF000000"
                assert not str(color).endswith("0000FF"), f"formula in blue at {cell.coordinate}"
    assert comps["C5"].font.color.rgb.endswith("0000FF")     # lease switch is an input


def test_multiples_are_formulas_not_values(built):
    _, book = built
    ws = book.wb["Comps"]
    r = book.rows()["AAA"][2]
    for col in MULT_COLS:
        assert str(ws[f"{col}{r}"].value).startswith("=IF(")
        assert ws[f"{col}{r}"].number_format.startswith('0.0"x"')
    a_row = book.rows()["AAA"][0]
    assert ws[f"M{a_row}"].value == f"=H{a_row}+I{a_row}+J{a_row}+K{a_row}-L{a_row}"
    assert ws[f"M{a_row}"].number_format.startswith("#,##0.0")


def test_target_below_peers_and_footnotes(built):
    _, book = built
    rows = book.rows()
    for block in range(3):
        assert rows["TGT"][block] > max(rows[p][block] for p in ("AAA", "FFF"))
    text = " ".join(str(c.value) for row in book.wb["Comps"].iter_rows() for c in row if c.value)
    assert "Enterprise value = market capitalisation" in text
    assert "Source: Yahoo Finance" in text
    assert "captive finance" in text                         # company-specific note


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
    rows = book.rows()
    for cc in list(res.peers) + [res.target]:
        a, _, c = rows[cc.ticker][:3]
        assert close(book.value("Comps", f"M{a}"), cc.bridge.enterprise_value / 1e6), cc.ticker
        for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
            got, m = book.value("Comps", f"{col}{c}"), cc.multiples[spec.key]
            assert (got == "NM") if m.is_nm else close(got, m.value), (cc.ticker, spec.key, got, m)


def test_stats_match_python_and_exclude_nm_and_outliers(built):
    res, book = built
    labels = book.rows("Comps", "A")
    for label, attr in [("Max", "max"), ("75th percentile", "p75"), ("Mean", "mean"), ("Median", "median"),
                        ("25th percentile", "p25"), ("Min", "min")]:
        r = labels[label][0]
        for spec, col in zip(MULTIPLE_SPECS, MULT_COLS):
            exp = res.stats[spec.key].get(attr)
            got = book.value("Comps", f"{col}{r}")
            assert (got == "NM") if exp is None else close(got, exp), (label, spec.key, got, exp)
    # EV/EBITDA LTM: AAA 5x, BBB 10x, CCC, FFF valid; DDD NM; EEE 250x outlier -> 4 in stats
    n_row = labels["Number of peers in statistics"][0]
    assert book.value("Comps", f"E{n_row}") == 4 == res.stats["ev_ebitda_ltm"].n


def test_implied_prices_match_python(built):
    res, book = built
    labels = book.rows("Comps", "A")
    for spec in MULTIPLE_SPECS:
        r = labels[spec.label][-1]                             # implied block = last occurrence
        iv = res.implied[spec.key]
        for col, attr in (("I", "low"), ("J", "mid"), ("K", "high")):
            exp = getattr(iv, attr)
            got = book.value("Comps", f"{col}{r}")
            assert (got == "NM") if exp is None else close(got, exp.share_price_local), (spec.key, attr)


# --- live recalculation -------------------------------------------------------------------------------

def test_changing_an_input_flows_through(built):
    res, book = built
    rows, labels = book.rows(), book.rows("Comps", "A")
    in_row = book.rows("Inputs", "A")["AAA"][0]
    a, _, c = rows["AAA"][:3]
    median_row = labels["Median"][0]
    before_ev = book.value("Comps", f"M{a}")
    before_median = book.value("Comps", f"E{median_row}")
    # Double AAA's share price on the Inputs sheet
    price = book.wb["Inputs"][f"{IN['price']}{in_row}"].value
    sol = book.recalc({("Inputs", f"{IN['price']}{in_row}"): price * 2})
    assert close(book.value("Comps", f"M{a}", sol), before_ev + 1000 / 1e6)          # market cap +1,000
    assert close(book.value("Comps", f"E{c}", sol), (before_ev + 1000 / 1e6) / (250 / 1e6))
    assert book.value("Comps", f"E{median_row}", sol) != before_median                # stats move


def test_lease_switch_and_outlier_cap_are_live(built):
    res, book = built
    rows, labels = book.rows(), book.rows("Comps", "A")
    a = rows["AAA"][0]
    sol = book.recalc({("Comps", "C5"): 0})                                           # exclude leases
    assert close(book.value("Comps", f"M{a}", sol), (1250 - 50) / 1e6)
    n_row = labels["Number of peers in statistics"][0]
    sol = book.recalc({("Comps", "C7"): 1000})                                        # raise EV/EBITDA cap
    assert book.value("Comps", f"E{n_row}", sol) == 5                                 # 250x peer now counted


def test_negative_ebitda_shows_nm_and_missing_debt_counts_as_zero(built):
    res, book = built
    rows = book.rows()
    assert book.value("Comps", f"E{rows['DDD'][2]}") == "NM"
    assert book.value("Comps", f"I{rows['BBB'][2]}") == "NM"                          # negative net income
    assert book.value("Comps", f"I{rows['CCC'][0]}") == 0                             # debt missing -> 0


def test_currency_columns_and_fx(built):
    _, book = built
    rows = book.rows()
    ws = book.wb["Comps"]
    assert ws[f"D{rows['CCC'][0]}"].value == "EUR"
    assert close(book.value("Comps", f"E{rows['CCC'][0]}"), 1.10)
    assert close(book.value("Comps", f"E{rows['FFF'][0]}"), 0.0065)
    # JPY company: EV in USD m = (150,000 + 30,000 - 10,000) x 0.0065 / 1e6
    assert close(book.value("Comps", f"M{rows['FFF'][0]}"), 170000 * 0.0065 / 1e6)


def test_exclude_leases_config_sets_switch(tmp_path):
    path = export_comps(sample_result(CompsConfig(include_leases=False)), tmp_path / "x.xlsx")
    assert load_workbook(path)["Comps"]["C5"].value == 0


def test_default_path_in_output_folder(tmp_path, monkeypatch):
    import comps.output.excel as xl
    monkeypatch.setattr(xl, "OUTPUT_DIR", tmp_path)
    path = export_comps(sample_result())
    assert path.parent == tmp_path and path.name == "TGT_comps_2026-12-11.xlsx"
