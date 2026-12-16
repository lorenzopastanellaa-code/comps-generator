from datetime import date
from io import BytesIO

from openpyxl import load_workbook
import pandas as pd

from comps import model_estimates as models


def test_exact_listing_currency_and_date():
    csv = """symbol,company,fair_value,currency,valuation,as_of
RACE.US,Ferrari,400,USD,neutral,2026-12-15
XYZ.US,Wrong currency,11,EUR,neutral,2026-12-15
AMD.US,Future,200,USD,neutral,2026-12-17
NVDA.US,=example,123,USD,neutral,2026-12-15
KO.US,Missing,,USD,unknown,2026-12-15
"""
    data = models.parse(csv.encode(), {"RACE.MI": "EUR", "AMD.US": "USD", "XYZ.US": "USD",
                                      "NVDA.US": "USD", "KO.US": "USD"}, date(2026, 12, 16))
    assert list(data) == ["NVDA.US"]
    sheet = load_workbook(BytesIO(models.workbook(list(data.values())))).active
    assert sheet["B5"].data_type == "s" and sheet["D5"].value == 123
    assert "Model estimates" in sheet["A1"].value and sheet["B2"].value == models.SOURCE


def test_cohort_excludes_other_currencies_and_industries():
    companies = pd.DataFrame(dict(industry=["A", "B", "A", "A"], currency=["EUR", "EUR", "USD", "EUR"],
                                  market_cap_category=["Large"] * 4, country=["Italy"] * 4),
                             index=["ENI.MI", "B.MI", "D", "E.DE"])
    assert models.cohort(companies, "ENI.MI") == (("ENI.MI", "EUR"), ("E.XETRA", "EUR"))
    assert not models.cohort(companies, "UNKNOWN")


def test_estimates_only_on_explicit_selection(monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from comps import pipeline
    from comps.ui import model_estimates
    from tests.desk_app import services

    svc = services("AAPL")
    monkeypatch.setattr(pipeline, "default_services", lambda: svc)
    from comps import refresh
    monkeypatch.setattr(refresh, "load_latest", lambda folder: None)
    calls = []

    def data(listings):
        calls.append(listings)
        return {s: {"Listing": s, "Company": s, "Currency": c, "Model value": 40,
                    "Model assessment": "neutral", "As of": date(2026, 12, 14)} for s, c in listings}

    monkeypatch.setattr(model_estimates, "estimates", data)
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60)
    at.session_state["pending_query"] = "AAPL"
    at.run()
    assert not calls and not at.exception
    at.toggle(key="estimates_AAPL").set_value(True).run()
    assert calls and not at.exception
    assert any(d.proto.label == "Download model estimates" for d in at.get("download_button"))
    assert not any(d.proto.label == "Download Excel" for d in at.get("download_button"))
