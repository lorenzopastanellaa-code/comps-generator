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
                        lambda: pipeline.Services(FullStub(DATA), StubFx(), make_universe()))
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
    mult = next(d.value for d in at.dataframe if "TGT (target)" in d.value.index)
    assert "TGT (target)" in mult.index and "Median" in mult.index
    notes = at.tabs[3].markdown[0].value
    assert "AUT3: dropped" in notes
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
