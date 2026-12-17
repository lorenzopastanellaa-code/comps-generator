from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from comps.market_close import Quote, compare, twse_rows, workbook


def test_exchange_joins_by_code_and_date():
    profile = [{"公司代號": "2330", "英文簡稱": "TSMC", "產業別": "24"}]
    prices = [{"Date": "1151215", "Code": "2330", "ClosingPrice": "2000.00"}]
    ratios = [{"Date": "1151215", "Code": "2330", "PEratio": "20.36", "PBratio": "-"}]
    stock = twse_rows(profile, prices, ratios)["2330.TW"]
    assert stock.day == date(2026, 12, 15) and stock.pe == 20.36 and stock.pb is None
    ratios[0]["Date"] = "1151214"
    assert not twse_rows(profile, prices, ratios)


def test_close_range_and_workbook():
    def row(ticker, pe, day=15):
        return Quote(ticker, "=fake", "Tech", date(2026, 12, day), "TWD", 200, pe, None)
    target = row("X", 20)
    peers = [row("A", 10), row("B", 15), row("C", 20), row("D", 108), row("E", None)]
    assert compare(target, peers, "pe") == pytest.approx((125, 150, 175))
    assert compare(target, peers, "pb") is None
    for bad in (target, row("Z", 20, 14), peers[0]):
        with pytest.raises(ValueError):
            compare(target, peers + [bad], "pe")
    sheet = load_workbook(BytesIO(workbook(target, peers, "TWSE")))["Market close"]
    assert sheet["B6"].data_type == "s" and sheet["B6"].value == "=fake"
    assert sheet["D11"].value is None
    assert sheet["E6"].value is None
    assert sheet["F10"].data_type == "f"


def test_tpex_joins_and_excludes_other_industries():
    from comps.market_close import candidates, tpex_rows
    symbol = {"SecuritiesCompanyCode": "1240"}
    profile = [dict(symbol, Symbol="MORNSUN", SecuritiesIndustryCode="33")]
    prices = [dict(symbol, Close="52.1", Date="1151215")]
    ratios = [dict(symbol, Date="1151215", PriceEarningRatio="11.33", PriceBookRatio="1.60")]
    q = tpex_rows(profile, prices, ratios)["1240.TWO"]
    assert q.price == 52.1 and q.pb == 1.6
    other = Quote("1234.TWO", "Other", "24", q.day, "TWD", 11, 12, 3)
    assert candidates(q, {q.ticker: q, other.ticker: other}) == []


def test_exchange_route_without_yahoo(monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from comps.ui import market_close
    from comps import pipeline
    from tests.desk_app import services

    monkeypatch.setattr(pipeline, "default_services", lambda: services("2330.TW"))
    def market(source):
        assert source == "TWSE"
        rows = [Quote(f"{i}.TW", "Company", "24", date(2025, 6, 3), "TWD", 20, 10, 4)
                for i in range(2330, 2336)]
        return {q.ticker: q for q in rows}

    monkeypatch.setattr(market_close, "quotes", market)
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
    at.run()
    assert not at.exception
    at.button(key="venue_2330.TW").click().run()
    assert not at.error and not at.exception
    assert any("2330.TW" in h.value for h in at.subheader)
    assert any(d.proto.label == "Download Excel" for d in at.get("download_button"))
    at.session_state["pending_query"] = "AAPL"
    at.run()
    assert not at.exception and "close_symbol" not in at.session_state
