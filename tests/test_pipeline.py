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
        if ticker in ("AUT3", "PART2"):          # PART2 ranks in the default top 4: tests a dropped peer
            raise DataFetchError(f"{ticker}: no data")
        ccy = "EUR" if ticker.endswith(".DE") else "USD"
        return make_company(ticker, price_currency=ccy, financial_currency=ccy, estimates_currency=ccy,
                            data_date=date(2026, 12, 11))


def test_run_comps_end_to_end(tmp_path):
    run = run_comps("TGT", max_peers=4, peer_config=PeerConfig(min_peers=3, top_n=4),
                    provider=FullStub(DATA), fx_provider=StubFx(), universe=make_universe())
    res = run.result
    assert res.target.ticker == "TGT"
    assert "PART2" in run.failures and "PART2" not in [p.ticker for p in res.peers]
    assert {p.company.fx.reporting_currency for p in res.peers} == {"USD"}
    eur = next(p for p in res.peers if p.ticker == "EUAUTO.DE")
    assert eur.company.fx.rate_financials == 1.10
    path = export_comps(res, tmp_path / "e2e.xlsx", run.selection, run.failures)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Comps", "Implied Valuation", "Company Data", "Notes", "Peer Selection"]
    text = " ".join(str(c.value) for row in wb["Comps"].iter_rows() for c in row if c.value)
    assert "Peers dropped" in text and "PART2" in text


# --- Phase 5: two-step pipeline (edit the peer list in between) ---------------------------------

import io  # noqa: E402

import pytest  # noqa: E402

from comps.calc.multiples import CompsConfig  # noqa: E402
from comps.output.excel import default_filename, workbook_bytes  # noqa: E402
from comps.pipeline import Services, build_from_tickers, peer_config_for  # noqa: E402


def test_build_from_tickers_uses_exactly_the_given_list():
    run = build_from_tickers("TGT", ["PART1", "TGT", "LUX1", "PART1", "AUT3"], "USD",
                             provider=FullStub(DATA), fx_provider=StubFx())
    # target removed from its own peer list, duplicates dropped, failures reported
    assert [p.ticker for p in run.result.peers] == ["PART1", "LUX1"]
    assert run.failures == {"AUT3": "AUT3: no data"}
    assert run.selection is None


def test_build_from_tickers_converts_to_reporting_currency():
    run = build_from_tickers("TGT", ["EUAUTO.DE"], "EUR", CompsConfig(include_leases=False),
                             provider=FullStub(DATA), fx_provider=StubFx())
    assert run.result.currency == "EUR"
    assert run.result.config.include_leases is False


def test_build_from_tickers_needs_a_peer():
    with pytest.raises(ValueError):
        build_from_tickers("TGT", ["TGT"], provider=FullStub(DATA), fx_provider=StubFx())
    with pytest.raises(DataFetchError):
        build_from_tickers("TGT", ["AUT3"], provider=FullStub(DATA), fx_provider=StubFx())


def test_peer_config_for():
    cfg = peer_config_for(7, (0.2, 5.0), "Europe")
    assert (cfg.min_peers, cfg.top_n, cfg.size_band, cfg.region) == (7, 7, (0.2, 5.0), "Europe")
    with pytest.raises(ValueError):
        peer_config_for(7, (1.5, 5.0))


def test_services_universe_is_lazy():
    u = make_universe()
    svc = Services(FullStub(DATA), StubFx(), u, None)
    assert svc.universe is u


def test_workbook_bytes_matches_export(tmp_path):
    run = run_comps("TGT", max_peers=4, peer_config=PeerConfig(min_peers=3, top_n=4),
                    provider=FullStub(DATA), fx_provider=StubFx(), universe=make_universe())
    data = workbook_bytes(run.result, run.selection, run.failures)
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Comps", "Implied Valuation", "Company Data", "Notes", "Peer Selection"]
    on_disk = load_workbook(export_comps(run.result, tmp_path / "x.xlsx", run.selection, run.failures))
    cells = lambda w: [(c.coordinate, c.value) for c in w["Comps"].iter_rows() for c in c if c.value is not None]  # noqa: E731
    assert cells(wb) == cells(on_disk)
    assert default_filename(run.result) == "TGT_comps_2026-12-11.xlsx"
