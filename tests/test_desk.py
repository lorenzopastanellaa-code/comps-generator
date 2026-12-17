"""Reconcile recorded inputs and actual exported formulas, including the missing-bridge case."""
from datetime import date

import pytest

from comps.calc.multiples import build_comps
from comps.calc.target_price import target_price
from comps.output.excel import IN, workbook_bytes
from comps.ui import desk
from tests import test_excel as excel


def reconcile(result, path):
    book = excel.Book(path)
    excel._no_errors(book)
    excel._stats_equal_python(book, result)
    excel.test_ev_and_multiples_match_python((result, book))
    excel.test_implied_prices_match_python((result, book))
    tp = target_price(result)
    assert excel._tp_values(book) == pytest.approx((tp.low, tp.mid, tp.high))
    for cc in [result.target, *result.peers]:
        c = cc.company
        row = excel.input_row(book, cc.ticker)
        sheet = book.wb[excel.CD]
        assert sheet[f"{IN['price_date']}{row}"].value.date() == c.data_date
        assert sheet[f"{IN['price_ccy']}{row}"].value == c.fx.original_price_currency
        assert sheet[f"{IN['fx_price']}{row}"].value == pytest.approx(c.fx.rate_price)
    return book


@pytest.mark.parametrize("mode,mid,count", [("auto", 142.16, 7), ("curated", 199.99, 6)])
def test_ferrari(tmp_path, mode, mid, count):
    result, option, tp = desk.ferrari(mode)
    assert tp.current == 380.25 and tp.mid == pytest.approx(mid, abs=.005)
    assert result.stats["ev_ebitda_ltm"].n == count
    assert desk.field(mode).layout.xaxis.range == desk.field("auto").layout.xaxis.range
    path = tmp_path / "demo.xlsx"
    path.write_bytes(desk.demo_book(mode))
    assert desk.snapshot_date("RACE.MI", path.read_bytes()) == date(2026, 12, 11)
    assert desk.snapshot_date("AAPL", path.read_bytes()) is None
    assert desk.snapshot_date("AAPL", b"broken") is None
    book = reconcile(result, path)
    assert option.label in excel.all_text(book.wb[excel.IV])


def test_missing_cash_keeps_pe_prices(tmp_path):
    result = build_comps(excel._peers(), excel._target(cash=None, preferred_equity=None))
    assert result.implied["ev_revenue_ltm"].mid is None
    assert result.implied["pe_ltm"].mid.enterprise_value is None
    path = tmp_path / "cash.xlsx"
    path.write_bytes(workbook_bytes(result))
    reconcile(result, path)


def test_price_scale_uses_both_recorded_blends():
    html = desk.price_scale()
    for mode, name in (("auto", "auto"), ("curated", "lux")):
        tp = desk.ferrari(mode)[2]
        assert f"--{name}-mid:{100 * tp.mid / tp.current:.4f}%" in html
        assert f"--{name}-start:{100 * tp.low / tp.current:.4f}%" in html
        assert f"--{name}-span:{(tp.high - tp.low) / tp.current:.6f}" in html
        assert f"€{tp.mid:.2f}" in html
    assert "Market €380.25" in html
