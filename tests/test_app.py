"""Streamlit app driven headlessly with streamlit.testing (stub data layer, offline)."""

import re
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


def banners(at, level=None):
    """Plain text of the theme banners (st.html) on the page, optionally of one level ('poor', 'caution', 'ok')."""
    import html
    import re

    marker = f"cmp-banner is-{level}" if level else "cmp-banner is-"
    bodies = [h.proto.body for h in at.get("html") if marker in h.proto.body]
    return [html.unescape(re.sub(r"<[^>]+>", " ", b)) for b in bodies]


def test_landing_page(app):
    assert not app.exception
    hero = next(h.proto.body for h in app.get("html") if "cmp-hero" in h.proto.body)
    assert "Global Trading Comps" in re.sub(r"<[^>]+>", "", hero) and "<h1" in hero
    assert "cmp-step" in "".join(h.proto.body for h in app.get("html"))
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


# --- search by company name, case study, default company (D-056, D-057) ---------------------------------

def test_default_company_is_not_a_per_ticker_special_case(app):
    from comps.reference import curated_peers_for
    from comps.ui.view import DEFAULT_TICKER

    assert app.sidebar.text_input[0].value == DEFAULT_TICKER
    assert app.sidebar.text_input[0].label == "Company or ticker"
    assert curated_peers_for(DEFAULT_TICKER) is None          # the landing company shows the automatic screen


def test_company_name_resolves_and_the_link_keeps_the_ticker(app):
    at = find_peers(app, ticker="target motors")
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Target Motors"
    assert at.query_params["ticker"] == "TGT"                 # shareable link uses the resolved ticker
    assert at.sidebar.text_input[0].value == "TGT"
    assert any("'target motors' → **Target Motors — TGT" in c.value for c in at.sidebar.caption)


def test_ambiguous_name_lists_companies_and_runs_the_one_chosen(app):
    at = find_peers(app, ticker="auto")
    assert not at.exception
    assert "selection" not in at.session_state                # nothing was guessed
    assert any("Several companies match 'auto'" in w for w in banners(at, "caution"))
    labels = [b.label for b in at.sidebar.button]
    assert any(l.startswith("Auto One — AUT1 · ") for l in labels)
    next(b for b in at.sidebar.button if b.label.startswith("Auto Two — AUT2")).click()
    at.run()
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Auto Two"
    assert at.query_params["ticker"] == "AUT2"
    assert not any("Several companies" in w for w in banners(at))           # the question is gone


def test_unknown_name_shows_an_error_and_runs_nothing(app):
    at = find_peers(app, ticker="nothing like this")
    assert not at.exception and "selection" not in at.session_state
    assert any("No company or ticker matches" in e.value for e in at.error)


def test_case_study_button_opens_the_company_with_the_peer_set_toggle(monkeypatch):
    import comps.reference as R
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "Classified as an automaker, priced as luxury.", ("LUX1",),
                       "Target — auto vs luxury peers")
    monkeypatch.setattr(R, "peer_overrides", lambda: {"TGT": cur})
    monkeypatch.setattr(pipeline, "default_services",
                        lambda: pipeline.Services(FullStub(DATA), StubFx(), make_universe(), None))
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    label = "Case study: Target — auto vs luxury peers"
    assert sum(b.label == label for b in at.button) == 2      # sidebar and landing page
    next(b for b in at.sidebar.button if b.label == label).click()
    at.run()
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Target Motors"
    assert at.session_state["peer_set"] == "auto"             # opens on the automatic screen ...
    toggle = at.get("button_group")[0]                        # ... with the curated set one click away
    assert [o.content for o in toggle.proto.options] == ["Auto-selected", "Luxury peers (curated)"]


def test_app_starts_and_screens_when_the_description_vectors_cannot_be_loaded(monkeypatch):
    """Streamlit Cloud only downloads the vectors; if that fails the screen must still work (D-051)."""
    import comps.peers.embeddings as E

    monkeypatch.setattr(E, "_download", lambda url, path, timeout=60: False)
    monkeypatch.setattr(E, "EMBEDDINGS_PATH", Path("/nonexistent/embeddings.npz"))
    assert E.load_descriptions(Path("/nonexistent/embeddings.npz")) is None
    monkeypatch.setattr(pipeline, "default_services",
                        lambda: pipeline.Services(FullStub(DATA), StubFx(), make_universe(), None))
    at = AppTest.from_file(str(APP), default_timeout=60)
    at.run()
    at = find_peers(at)
    assert not at.exception and not at.error
    assert any("Business-description similarity unavailable" in w for w in banners(at, "caution"))
    assert any("4 peers selected" in c.value for c in at.caption)


# --- peer sets: control, switching without a new screen, comparability banner, links (D-058, D-059) ---------

from comps.calc.comparability import CAUTION, OK, POOR, ComparabilityCheck, Finding  # noqa: E402
from tests.test_pipeline import INDUSTRY_LABEL, PROFILE_LABEL, fake_alternatives  # noqa: E402

AUTO_LABEL = "Auto-selected"


class CountingProvider(FullStub):
    """Counts screening calls: a new screen shows up as new calls."""

    def __init__(self, data):
        super().__init__(data)
        self.screens = 0

    def screen(self, ticker, refresh=False):
        self.screens += 1
        return super().screen(ticker, refresh)


@pytest.fixture
def provider():
    return CountingProvider(DATA)


def make_app(monkeypatch, provider, alternatives=True, query=None):
    if alternatives:
        monkeypatch.setattr(pipeline, "build_alternatives", fake_alternatives)
    monkeypatch.setattr(pipeline, "default_services",
                        lambda: pipeline.Services(provider, StubFx(), make_universe(), None))
    at = AppTest.from_file(str(APP), default_timeout=60)
    if query:
        at.query_params.update(query)
    at.run()
    return at


def verdict(level, reasons=()):
    return lambda result, config=None, alternatives=(): ComparabilityCheck(
        level, tuple(Finding(k, k, None, None, None, level, text) for k, text in reasons), alternatives=alternatives)


def control(at):
    return at.get("button_group")[0]


def pick(at, label):
    control(at).set_value(label)       # a segmented control: selecting an option
    at.run()
    return at


def ticked(at):
    return list(at.session_state["base_chosen"] or at.session_state["selection"].top(4).index)


def test_peer_set_control_lists_auto_then_the_alternatives(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    assert not at.exception and not at.error
    assert [o.content for o in control(at).proto.options] == [AUTO_LABEL, INDUSTRY_LABEL, PROFILE_LABEL]
    assert any("Companies ranked by one similarity score" in c.value for c in at.caption)
    assert any(c.value.endswith("Margins and growth: in line with the target.") for c in at.caption)


def test_no_control_without_alternatives_or_a_curated_set(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider, alternatives=False))
    assert not at.exception and not at.get("button_group")
    assert not any("Companies ranked by one similarity score" in c.value for c in at.caption)


def test_switching_set_does_not_screen_again_and_changes_the_ticked_peers(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    auto_peers = ticked(at)
    screens = provider.screens
    pick(at, INDUSTRY_LABEL)
    assert not at.exception and not at.error
    assert provider.screens == screens                        # same screen, only re-ranked
    option = at.session_state["set_option"]
    assert option.key == "industry" and at.session_state["peer_set"] == "industry"
    assert ticked(at) == list(option.tickers) != auto_peers
    assert any("How the industry set was built." in c.value for c in at.caption)
    assert at.query_params["set"] == "industry"
    pick(at, AUTO_LABEL)
    assert provider.screens == screens and ticked(at) == auto_peers and at.query_params["set"] == "auto"


def test_the_sets_table_shows_the_rule_column_for_an_alternative(monkeypatch, provider):
    from comps.ui.view import candidates_frame

    at = find_peers(make_app(monkeypatch, provider))
    pick(at, PROFILE_LABEL)
    option = at.session_state["set_option"]
    frame = candidates_frame(at.session_state["selection"], 4, at.session_state["base_chosen"], option)
    assert list(frame["Ticker"][:4]) == list(option.tickers) and frame["Use"][:4].all()
    assert frame.columns[-2] == "Profile fit (0-1)" and frame["Profile fit (0-1)"][:4].notna().all()
    assert frame["Profile fit (0-1)"][4:].isna().all()        # peers outside the set have no rule value
    assert "Profile fit (0-1)" not in candidates_frame(at.session_state["selection"], 4).columns


def test_banner_levels(monkeypatch, provider):
    texts = {}
    for level in (POOR, CAUTION, OK):
        monkeypatch.setattr(pipeline, "assess_comps", verdict(level, [("margin", f"reason for {level}")] * (level != OK)))
        at = find_peers(make_app(monkeypatch, provider))
        button(at, "Build comps").click()
        at.run()
        assert not at.exception
        texts[level] = (banners(at, "poor"), banners(at, "caution"), [c.value for c in at.caption])
        assert not at.error                                  # the verdict is a banner, never an exception box
    errors, warnings, _ = texts[POOR]
    assert len(errors) == 1 and "reason for poor" in errors[0] and "Other peer sets are available" in errors[0]
    assert INDUSTRY_LABEL in errors[0] and PROFILE_LABEL in errors[0]
    errors, warnings, _ = texts[CAUTION]
    assert not errors and sum("reason for caution" in w for w in warnings) == 1
    errors, warnings, captions = texts[OK]
    assert not errors and not any("Comparability" in w for w in warnings)
    assert any(c.endswith("Comparability check: The peer set looks comparable to the target on the measures "
                          "checked.") for c in captions)


def test_old_sanity_warning_is_gone(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    button(at, "Build comps").click()
    at.run()
    assert not any("market price" in w.lower() for w in banners(at))
    assert any("Comparability check" in c.value for c in at.caption)      # one quiet line, a check was made


def test_banner_names_the_other_sets_after_an_alternative_build(monkeypatch, provider):
    monkeypatch.setattr(pipeline, "assess_comps", verdict(CAUTION, [("growth", "growth gap")]))
    at = find_peers(make_app(monkeypatch, provider))
    pick(at, INDUSTRY_LABEL)
    button(at, "Build comps").click()
    at.run()
    banner = next(w for w in banners(at, "caution") if "growth gap" in w)
    assert f"{AUTO_LABEL}, {PROFILE_LABEL}" in banner and INDUSTRY_LABEL not in banner
    assert at.session_state["run"].peer_set.key == "industry"
    assert any(c.value == f"Peer set: {INDUSTRY_LABEL}" for c in at.caption)
    assert at.query_params["build"] == "1" and at.query_params["set"] == "industry"


def test_automatic_build_records_its_set(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    button(at, "Build comps").click()
    at.run()
    run = at.session_state["run"]
    assert run.peer_set.key == "auto" and [o.key for o in run.alternatives] == ["industry", "profile"]
    assert any(c.value == f"Peer set: {AUTO_LABEL}" for c in at.caption)


def test_hand_edited_list_is_a_custom_list(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    pick(at, INDUSTRY_LABEL)
    at.text_input[0].set_value("part1")
    button(at, "Add peers").click()                           # adds a peer: now different from the set
    at.run()
    assert not at.exception and not at.error
    assert any("Custom list (edited)" in c.value and "started from Same industry" in c.value for c in at.caption)
    button(at, "Build comps").click()
    at.run()
    run = at.session_state["run"]
    assert run.peer_set is None and "PART1" in [p.ticker for p in run.result.peers]
    assert any(c.value == "Peer set: custom list (edited)" for c in at.caption)
    assert at.session_state["peer_set"] == "industry"          # the control still shows where it started


def test_unticking_a_peer_makes_a_custom_list_too(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    key = f"peers_editor_{at.session_state['editor_version']}"
    at.session_state[key] = {"edited_rows": {0: {"Use": False}}, "added_rows": [], "deleted_rows": []}
    at.run()
    assert any("Custom list (edited)" in c.value for c in at.caption)
    button(at, "Build comps").click()
    at.run()
    assert at.session_state["run"].peer_set is None


def test_link_round_trip_for_an_alternative(monkeypatch, provider):
    at = make_app(monkeypatch, provider, query={"ticker": "TGT", "peers": "4", "set": "profile", "build": "1"})
    assert not at.exception and not at.error
    assert at.session_state["peer_set"] == "profile"
    assert at.session_state["run"].peer_set.key == "profile"
    run = at.session_state["run"]
    built = [p.ticker for p in run.result.peers] + list(run.failures)
    assert sorted(built) == sorted(at.session_state["set_option"].tickers)    # the link's set, unedited
    assert at.query_params["set"] == "profile" and at.query_params["build"] == "1"
    assert not at.session_state["set_note"]
    assert control(at).proto.default == [2]                                    # the control shows the third option


def test_link_with_an_unavailable_set_falls_back_with_a_visible_note(monkeypatch, provider):
    monkeypatch.setattr(pipeline, "build_alternatives", lambda s, n, max_sets=2: fake_alternatives(s, n)[:1])
    at = make_app(monkeypatch, provider, alternatives=False, query={"ticker": "TGT", "peers": "4", "set": "profile"})
    assert not at.exception and not at.error
    assert at.session_state["peer_set"] == "auto"
    note = [i.value for i in at.info if "'profile' is not available for TGT" in i.value]
    assert note and "showing the automatic set" in note[0] and "available: auto, industry" in note[0]


def test_link_with_a_junk_set_also_falls_back_with_a_note(monkeypatch, provider):
    at = make_app(monkeypatch, provider, alternatives=False, query={"ticker": "TGT", "peers": "4", "set": "nonsense"})
    assert at.session_state["peer_set"] == "auto"
    assert any("'nonsense' is not available" in i.value for i in at.info)


def test_link_asking_for_a_curated_set_the_company_lacks_says_so(monkeypatch, provider):
    at = make_app(monkeypatch, provider, alternatives=False, query={"ticker": "TGT", "peers": "4", "set": "curated"})
    assert at.session_state["peer_set"] == "auto"
    assert any("no hand-picked peer set for TGT" in i.value for i in at.info)


def test_note_disappears_once_the_user_picks_a_set(monkeypatch, provider):
    at = make_app(monkeypatch, provider, query={"ticker": "TGT", "peers": "4", "set": "nonsense"})
    assert any("not available" in i.value for i in at.info)
    pick(at, INDUSTRY_LABEL)
    assert not any("not available" in i.value for i in at.info)


def test_curated_set_and_alternatives_share_one_control(monkeypatch, provider):
    import comps.reference as R
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "Priced as luxury.", ("LUX1",), None)
    monkeypatch.setattr(R, "peer_overrides", lambda: {"TGT": cur})
    at = find_peers(make_app(monkeypatch, provider))
    assert [o.content for o in control(at).proto.options] == [AUTO_LABEL, INDUSTRY_LABEL, PROFILE_LABEL,
                                                              "Luxury peers (curated)"]
    screens = provider.screens
    pick(at, "Luxury peers (curated)")                         # curated needs its own screen (today's path)
    assert provider.screens > screens and at.session_state["peer_set"] == "curated"
    assert at.session_state["selection"].curated is not None
    screens = provider.screens
    pick(at, INDUSTRY_LABEL)                                   # and leaving it screens again, automatic this time
    assert provider.screens > screens and at.session_state["peer_set"] == "industry"
    assert at.session_state["selection"].curated is None
