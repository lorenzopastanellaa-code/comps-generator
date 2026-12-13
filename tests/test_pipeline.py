"""End-to-end pipeline with stub providers: select -> fetch -> FX -> comps -> Excel."""

from datetime import date

from openpyxl import load_workbook

from comps.data.fetch import DataFetchError
from comps.output.excel import export_comps
from comps.peers.select import PeerConfig
from comps.pipeline import run_comps
from tests.conftest import make_company
from tests.test_select import DATA, StubFx, StubProvider, make_universe


class FullStub(StubProvider):
    """Screening data from test_select + full CompanyData from the factory."""

    def fetch(self, ticker, refresh=False):
        if ticker == "AUT3":
            raise DataFetchError("AUT3: no data")
        ccy = "EUR" if ticker.endswith(".DE") else "USD"
        return make_company(ticker, price_currency=ccy, financial_currency=ccy, estimates_currency=ccy,
                            data_date=date(2026, 12, 11))


def test_run_comps_end_to_end(tmp_path):
    run = run_comps("TGT", max_peers=4, peer_config=PeerConfig(min_peers=3, top_n=4),
                    provider=FullStub(DATA), fx_provider=StubFx(), universe=make_universe())
    res = run.result
    assert res.target.ticker == "TGT"
    assert "AUT3" in run.failures and "AUT3" not in [p.ticker for p in res.peers]
    assert {p.company.fx.reporting_currency for p in res.peers} == {"USD"}
    eur = next(p for p in res.peers if p.ticker == "EUAUTO.DE")
    assert eur.company.fx.rate_financials == 1.10
    path = export_comps(res, tmp_path / "e2e.xlsx", run.selection, run.failures)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Comps", "Inputs", "Peer Selection"]
    text = " ".join(str(c.value) for row in wb["Comps"].iter_rows() for c in row if c.value)
    assert "Peers dropped" in text and "AUT3" in text
