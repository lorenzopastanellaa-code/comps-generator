"""Streamlit app driven headlessly with streamlit.testing (stub data layer, offline)."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import comps.pipeline as pipeline
from tests.test_pipeline import FullStub
from tests.test_select import DATA, StubFx, make_universe

APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(pipeline, "default_services",
                        lambda: pipeline.Services(FullStub(DATA), StubFx(), make_universe(), None))
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    return at


def find_peers(at, ticker="TGT", n=4):
    at.sidebar.text_input[0].set_value(ticker)
    at.sidebar.slider[0].set_value(n)
    at.sidebar.button[0].click()      # the form's "Find peers"
    at.run()
    return at


def button(at, label):
    return next(b for b in at.button if b.label == label)


def test_landing_page(app):
    assert not app.exception
    assert app.title[0].value == "Global Trading Comps"
    assert "Find peers" in app.markdown[0].value


def test_find_peers_shows_editable_list(app):
    at = find_peers(app)
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Target Motors"
    assert any("4 peers selected" in c.value for c in at.caption)
    assert not button(at, "Build comps").disabled


def test_build_comps_preview_and_download(app):
    at = find_peers(app)
    button(at, "Build comps").click()
    at.run()
    assert not at.exception and not at.error
    assert at.subheader[1].value == "2 · Comps for TGT Corp (USD)"
    tabs = [t.label for t in at.tabs]
    assert tabs == ["Multiples", "EV build-up", "Implied valuation", "Notes & flags"]
    tables = [h.proto.body for h in at.get("html")]
    mult = next(t for t in tables if "TGT (target)" in t and "EV / LTM EBITDA" in t)
    assert "Median" in mult and "Peers in statistics" in mult and 'class="bank"' in mult
    notes = at.tabs[3].markdown[0].value
    assert "PART2: dropped" in notes
    dl = at.get("download_button")[0]
    assert dl.proto.label == "Download Excel"


def test_add_peer_manually(app):
    at = find_peers(app, n=3)
    at.text_input[0].set_value("lux1, TGT")            # target itself is ignored
    button(at, "Add peers").click()
    at.run()
    assert not at.exception and not at.error
    assert any("4 peers selected" in c.value for c in at.caption)
    assert at.session_state["include"] == ["LUX1"]


def test_unknown_ticker_shows_error(app):
    at = find_peers(app, ticker="NOPE")
    assert not at.exception
    assert at.error and "Could not screen peers for NOPE" in at.error[0].value


def test_settings_change_after_build_prompts_rebuild(app):
    at = find_peers(app)
    button(at, "Build comps").click()
    at.run()
    assert not at.info
    at.sidebar.selectbox[1].set_value("EUR")          # [0] region (in the form), [1] currency
    at.run()
    assert any("press **Build comps**" in i.value for i in at.info)
    button(at, "Build comps").click()
    at.run()
    assert at.subheader[1].value == "2 · Comps for TGT Corp (EUR)"
    assert not at.info


def test_shareable_link_builds_everything(monkeypatch):
    monkeypatch.setattr(pipeline, "default_services",
                        lambda: pipeline.Services(FullStub(DATA), StubFx(), make_universe(), None))
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.query_params.update({"ticker": "tgt", "peers": "4", "ccy": "EUR", "build": "1"})
    at.run()
    assert not at.exception and not at.error
    assert at.subheader[1].value == "2 · Comps for TGT Corp (EUR)"
    assert at.query_params["build"] == "1" and at.query_params["ticker"] == "TGT"


def test_find_peers_updates_link(app):
    at = find_peers(app)
    assert at.query_params["ticker"] == "TGT" and at.query_params["peers"] == "4"
    assert "build" not in at.query_params


def test_rate_limit_message(monkeypatch):
    from comps.data.fetch import DataFetchError

    class Limited(FullStub):
        def screen(self, ticker, refresh=False):
            raise DataFetchError(f"{ticker}: could not download data from Yahoo Finance (Too Many Requests)")

    monkeypatch.setattr(pipeline, "default_services",
                        lambda: pipeline.Services(Limited(DATA), StubFx(), make_universe(), None))
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    at = find_peers(at)
    assert not at.exception
    assert "rate-limiting" in at.error[0].value


def test_daily_comps_section(monkeypatch, tmp_path):
    from datetime import date

    import comps.refresh as R

    class Runner:
        def __call__(self, ticker, out, wl):
            if ticker == "BAD":
                return False, "rate limited"
            out.write_bytes(b"x")
            return True, "ok"

    R.refresh(R.Watchlist(("AAPL", "BAD")), tmp_path, date(2026, 12, 14), Runner(), lambda s: None)
    monkeypatch.setattr(R, "SNAPSHOTS_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "default_services",
                        lambda: pipeline.Services(FullStub(DATA), StubFx(), make_universe(), None))
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    assert not at.exception
    assert any(h.value == "Daily comps" for h in at.sidebar.header)
    assert any("Latest refresh" in c.value for c in at.sidebar.caption)
    labels = [b.proto.label for b in at.get("download_button")]
    assert labels == ["AAPL"]
    assert any("Not available today: BAD" in c.value for c in at.sidebar.caption)


def test_daily_comps_section_before_first_refresh(monkeypatch, tmp_path):
    import comps.refresh as R

    monkeypatch.setattr(R, "SNAPSHOTS_DIR", tmp_path)
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    assert any("No automated refresh has run yet" in c.value for c in at.sidebar.caption)
