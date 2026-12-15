"""Offline Streamlit entry point used only by the browser smoke test."""
from datetime import date
import sys

import pandas as pd
import streamlit as st

from comps import pipeline
from comps.peers.universe import Universe
from tests.conftest import make_company
from tests.test_pipeline import FullStub
from tests.test_select import COLS, row, CD, AUTO_G, AUTOS, StubFx

NAMES = {"AAPL": "Apple Inc.", "RACE.MI": "Ferrari N.V.", "NESN.SW": "Nestle SA",
         "MSFT": "Microsoft", "ORCL": "Oracle", "DELL": "Dell", "IBM": "IBM", "HPQ": "HP"}


class Fixture(FullStub):
    def screen(self, ticker, refresh=False):
        if ticker == self.blocked:
            return None
        return super().screen(ticker)

    def failure_reason(self, ticker):
        if ticker == self.blocked:
            return "HTTP 403 Forbidden (stale cache ignored)"

    def fetch(self, ticker, refresh=False):
        ccy = {"RACE.MI": "EUR", "NESN.SW": "CHF"}.get(ticker, "USD")
        return make_company(ticker, name=NAMES[ticker] + " (fixture)", data_date=date(2026, 12, 11),
                            price_currency=ccy, financial_currency=ccy, estimates_currency=ccy)


def services(blocked=None):
    rows = {k: row(v, CD, AUTO_G, AUTOS, "United States") for k, v in NAMES.items()}
    universe = Universe.from_raw(pd.DataFrame.from_dict(rows, orient="index", columns=COLS))
    provider = Fixture({k: (100e9, .1, .2) for k in rows})
    provider.blocked = blocked
    return pipeline.Services(provider, StubFx(), universe, None)


if __name__ == "__main__":
    from streamlit.web import cli

    pipeline.default_services = lambda: services(st.query_params.get("blocked"))
    sys.argv = ["streamlit", "run", "app.py", *sys.argv[1:]]
    cli.main()
