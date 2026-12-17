"""Streamlit app driven headlessly with streamlit.testing (stub data layer, offline).

A company is requested through the session-state seam ``pending_query`` (AppTest cannot type a free name
into the search selectbox, which only accepts a value that is among its options); the page acts on it
exactly as it does after a click in the search box or on an example chip.
"""

import html as htmllib
import re
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import comps.pipeline as pipeline
import comps.refresh as R
from comps.calc.comparability import CAUTION, OK, POOR, ComparabilityCheck, Finding
from tests.conftest import make_company
from tests.test_pipeline import INDUSTRY_LABEL, PROFILE_LABEL, FullStub, fake_alternatives
from tests.test_select import DATA, StubFx, make_universe

APP = Path(__file__).resolve().parents[1] / "app.py"
AUTO_LABEL = "Auto-selected"
DISCLAIMER = "Educational, not investment advice"

SUMMARY = {
    "ticker": "ULVR.L", "name": "Unilever PLC", "short_name": "Unilever", "as_of": "2026-12-14", "currency": "USD",
    "n_peers": 7, "median_ev_ebitda": 12.0, "p25_ev_ebitda": 10.0, "p75_ev_ebitda": 14.0, "target_ev_ebitda": 10.8,
    "premium": -0.1, "peers": [{"ticker": "AAA", "ev_ebitda": 11.0, "in_stats": True}],
    "target_price": {"currency": "GBP", "current": 40.0, "low": 38.0, "mid": 44.0, "high": 50.0, "upside": 0.1,
                     "weights": "equal weights"},
    "comparability": "ok",
}


# --------------------------------------------------------------------------------------------- stubs

class CountingProvider(FullStub):
    """Counts screening calls: a new screen shows up as new calls."""

    def __init__(self, data):
        super().__init__(data)
        self.screens = 0

    def screen(self, ticker, refresh=False):
        self.screens += 1
        return super().screen(ticker, refresh)


class VariedProvider(FullStub):
    """Peers have half the target's EBITDA, so EV / EBITDA implies a higher price than P/E (which implies
    the current price): the weights then really move the blended price."""

    def fetch(self, ticker, refresh=False):
        if ticker in ("AUT3", "PART2"):
            return super().fetch(ticker, refresh)
        extra = {} if ticker == "TGT" else {"ebitda_ltm": 125.0}
        return make_company(ticker, data_date=date(2026, 12, 11), **extra)


class BankProvider(FullStub):
    """Every company is a bank: only P/E can be used."""

    def fetch(self, ticker, refresh=False):
        if ticker in ("AUT3", "PART2"):
            return super().fetch(ticker, refresh)
        return make_company(ticker, data_date=date(2026, 12, 11), sector="Financial Services",
                            industry="Banks - Regional")


@pytest.fixture(autouse=True)
def no_snapshots(monkeypatch, tmp_path):
    """No daily refresh has run and the landing preview has no stored summary, whatever the repo holds."""
    monkeypatch.setattr(R, "SNAPSHOTS_DIR", tmp_path)
    load = R.load_summary
    monkeypatch.setattr(R, "load_summary", lambda ticker, snapshots=tmp_path: load(ticker, snapshots))


def services(provider=None):
    provider = provider or FullStub(DATA)
    return lambda: pipeline.Services(provider, StubFx(), make_universe(), None)


def make_app(monkeypatch, provider=None, alternatives=False, query=None):
    if alternatives:
        monkeypatch.setattr(pipeline, "build_alternatives", fake_alternatives)
    monkeypatch.setattr(pipeline, "default_services", services(provider))
    at = AppTest.from_file(str(APP), default_timeout=60)
    if query:
        at.query_params.update(query)
    at.run()
    return at


@pytest.fixture
def app(monkeypatch):
    return make_app(monkeypatch)


@pytest.fixture
def provider():
    return CountingProvider(DATA)


# --------------------------------------------------------------------------------------------- helpers

def ask(at, query, n=4, peer_set=None):
    """Request a company through the seam the search box, the chips and the case-study buttons use."""
    at.sidebar.slider[0].set_value(n)
    at.session_state["pending_query"] = query
    if peer_set:
        at.session_state["pending_set"] = peer_set
    at.run()
    return at


def find_peers(at, ticker="TGT", n=4):
    return ask(at, ticker, n)


def button(at, label):
    return next(b for b in at.button if b.label == label)


def build(at):
    button(at, "Build comps").click()
    at.run()
    return at


def bodies(at) -> list[str]:
    """The page's HTML blocks, without the theme's own <style> and <script> blocks."""
    return [b for b in (h.proto.body for h in at.get("html")) if not b.lstrip().startswith(("<style", "<script"))]


def plain(markup: str) -> str:
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", markup))


def banners(at, level=None):
    """Plain text of the theme banners (st.html) on the page, optionally of one level ('poor', 'caution', 'ok')."""
    marker = f"cmp-banner is-{level}" if level else "cmp-banner is-"
    return [plain(b) for b in bodies(at) if marker in b]


def card_html(at) -> str:
    return next(b for b in bodies(at) if 'class="c-tp"' in b)


def card_price(at) -> float:
    return float(re.search(r'data-count="([\d.e+-]+)"', card_html(at)).group(1))


def weight_inputs(at) -> dict[str, float]:
    return {n.label: n.value for n in at.number_input if n.label.endswith("(%)")}


def weight_input(at, label_start):
    return next(n for n in at.number_input if n.label.startswith(label_start))


def captions(at) -> list[str]:
    return [c.value for c in at.caption]


def visible_text(at) -> str:
    """Everything the page says in words: markdown, captions, subheaders, labels, buttons, html."""
    parts = [m.value for m in at.markdown] + captions(at) + [s.value for s in at.subheader]
    parts += [b.label for b in at.button] + [plain(b) for b in bodies(at)]
    parts += [w.label for w in (*at.selectbox, *at.text_input, *at.number_input, *at.slider)]
    return "\n".join(parts)


def control(at):
    return at.get("button_group")[0]


def pick(at, label):
    control(at).set_value(label)       # a segmented control: selecting an option
    at.run()
    return at


def ticked(at):
    return list(at.session_state["base_chosen"] or at.session_state["selection"].top(4).index)


def verdict(level, reasons=()):
    return lambda result, config=None, alternatives=(), related=None: ComparabilityCheck(
        level, tuple(Finding(k, k, None, None, None, level, text) for k, text in reasons), alternatives=alternatives)


# --------------------------------------------------------------------------------------------- landing page

def test_landing_page(app):
    assert not app.exception
    page = bodies(app)
    head = next(b for b in page if "c-head" in b)
    assert "Global Trading Comps" in plain(head) and head.count("<h1") == 1
    assert 'class="marque"' in "".join(page) and "c-steps" not in "".join(page)       # no step strip on the landing page
    assert [b.label for b in app.button if b.label == "Find peers"] == ["Find peers"]
    assert "Gap to market" in "".join(page) and "€380.25" in "".join(page)
    assert app.button(key="venue_1240.TWO").label == "MORNSUN"
    assert not app.subheader                                                          # no section before a screen


def test_landing_page_has_the_search_in_the_main_area_not_the_sidebar(app):
    search = [s for s in app.selectbox if s.key and s.key.startswith("search_")]
    assert len(search) == 1 and search[0].label == "Company"
    assert search[0].value is None and search[0].placeholder == "Company or ticker"
    assert not [s for s in app.sidebar.selectbox if s.label == "Company"]
    assert not app.sidebar.text_input
    assert "Find peers" not in [b.label for b in app.sidebar.button]
    assert [b.label for b in app.sidebar.button] == ["Apply filters"] and app.sidebar.button[0].disabled


def test_landing_page_does_not_send_the_user_to_the_left_or_the_sidebar(app):
    text = re.sub(r"left[ -]out", "", visible_text(app), flags=re.I)        # "left out of the statistics" is fine
    assert not re.search(r"\bleft\b", text, re.I), re.findall(r".{30}\bleft\b.{30}", text, re.I)
    assert "sidebar" not in text.lower() and "side bar" not in text.lower()


def test_landing_page_offers_the_examples_and_the_method(app):
    from comps.ui.view import DEFAULT_TICKER, EXAMPLES

    chips = app.get("button_group")[1]
    assert [o.content for o in chips.proto.options] == [label for label, _ in EXAMPLES]
    assert len(EXAMPLES) == 6 and DEFAULT_TICKER in dict(EXAMPLES).values()
    assert any(e.label == "How the method works" for e in app.expander)


def test_landing_page_shows_the_stored_preview_when_there_is_one(monkeypatch):
    monkeypatch.setattr(R, "load_summary", lambda ticker, snapshots=None: dict(SUMMARY) if ticker == "ULVR.L" else None)
    at = make_app(monkeypatch)
    assert not at.exception
    card = next(b for b in bodies(at) if "c-prev" in b)
    assert "Unilever PLC" in card and "12.0x" in card and "44.00" in card and "2026-12-14" in card


def test_landing_page_without_a_stored_preview_has_no_preview_card(app):
    assert not any("c-prev" in b for b in bodies(app))


def test_default_company_is_not_a_per_ticker_special_case(app):
    from comps.reference import curated_peers_for
    from comps.ui.view import DEFAULT_TICKER

    assert curated_peers_for(DEFAULT_TICKER) is None          # the landing company shows the automatic screen
    assert "selection" not in app.session_state              # nothing runs until a company is asked for


def test_footer_disclaimer_on_the_landing_page_the_screen_and_the_results(app):
    def footers():
        return [plain(b) for b in bodies(app) if 'class="c-foot"' in b]

    assert len(footers()) == 1 and DISCLAIMER in footers()[0] and "Yahoo Finance" in footers()[0]
    find_peers(app)
    assert len(footers()) == 1 and DISCLAIMER in footers()[0]
    build(app)
    assert len(footers()) == 1 and DISCLAIMER in footers()[0]


def test_step_strip_appears_after_a_screen_and_links_to_the_sections(app):
    find_peers(app)
    strip = next(b for b in bodies(app) if "c-steps" in b)
    assert 'class="c-step is-active"' in strip and 'href="#screen"' in strip
    assert 'href="#value"' not in strip                                  # not reachable before Build
    build(app)
    strip = next(b for b in bodies(app) if "c-steps" in b)
    assert all(f'href="#{a}"' in strip for a in ("screen", "build", "value"))


def test_find_peers_without_a_company_asks_for_one(app):
    button(app, "Find peers").click()
    app.run()
    assert not app.exception and "selection" not in app.session_state
    assert any("Type a company name or a ticker first." in e.value for e in app.error)


# --------------------------------------------------------------------------------------------- search seam

def test_a_ticker_asked_through_the_seam_shows_the_editable_list(app):
    at = find_peers(app)
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Target Motors"
    assert any("4 peers selected" in c for c in captions(at))
    assert not button(at, "Build comps").disabled
    assert not any("c-how" in b for b in bodies(at))                    # the landing cards are gone
    assert "pending_query" not in at.session_state                      # the request was consumed


def test_a_company_name_asked_through_the_seam(app):
    at = ask(app, "luxury one")
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Luxury One"
    assert at.session_state["ticker"] == "LUX1"


def test_a_suggestion_picked_from_the_search_box_runs_a_screen(app):
    key = next(s.key for s in app.selectbox if s.key.startswith("search_"))
    app.selectbox(key=key).set_value("Target Motors (TGT)")
    app.run()
    assert not app.exception and not app.error
    assert app.subheader[0].value == "1 · Peers for Target Motors"
    assert app.session_state["ticker"] == "TGT"
    assert app.query_params["ticker"] == "TGT"


def test_search_suggestions_are_company_names_with_their_tickers(app):
    options = app.session_state["suggestions"]
    assert options["Target Motors (TGT)"] == "TGT" and options["Euro Auto (EUAUTO.DE)"] == "EUAUTO.DE"
    assert list(app.selectbox(key="search_0").options) == list(options)


def test_example_chip_runs_a_screen(monkeypatch):
    import comps.ui.view as view

    monkeypatch.setattr(view, "EXAMPLES", (("Target", "TGT"), ("Auto Two", "AUT2")))
    at = make_app(monkeypatch)
    chips = at.get("button_group")[1]
    assert [o.content for o in chips.proto.options] == ["Target", "Auto Two"]
    chips.set_value("Auto Two")
    at.run()
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Auto Two"
    assert at.session_state["peer_set"] == "auto" and at.query_params["ticker"] == "AUT2"
    assert at.session_state["examples"] is None                          # a chip is a button, not a lasting choice


def test_find_peers_updates_link(app):
    at = find_peers(app)
    assert at.query_params["ticker"] == "TGT" and at.query_params["peers"] == "4"
    assert "build" not in at.query_params


def test_unknown_ticker_shows_error(app):
    at = find_peers(app, ticker="NOPE")
    assert not at.exception
    assert at.error and "Could not screen peers for NOPE" in at.error[0].value


def test_company_name_resolves_and_the_link_keeps_the_ticker(app):
    at = find_peers(app, ticker="target motors")
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Target Motors"
    assert at.query_params["ticker"] == "TGT"                 # shareable link uses the resolved ticker
    assert any("'target motors' → **Target Motors — TGT" in c for c in captions(at))


def test_ambiguous_name_lists_companies_and_runs_the_one_chosen(app):
    at = find_peers(app, ticker="auto")
    assert not at.exception
    assert "selection" not in at.session_state                # nothing was guessed
    assert any("Several companies match 'auto'" in w for w in banners(at, "caution"))
    labels = [b.label for b in at.button]
    assert any(label.startswith("Auto One — AUT1 · ") for label in labels)
    next(b for b in at.button if b.label.startswith("Auto Two — AUT2")).click()
    at.run()
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Auto Two"
    assert at.query_params["ticker"] == "AUT2"
    assert not any("Several companies" in w for w in banners(at))           # the question is gone


def test_unknown_name_shows_an_error_and_runs_nothing(app):
    at = find_peers(app, ticker="nothing like this")
    assert not at.exception and "selection" not in at.session_state
    assert any("No company or ticker matches" in e.value for e in at.error)


def test_rate_limit_message(monkeypatch):
    from comps.data.fetch import DataFetchError

    class Limited(FullStub):
        def screen(self, ticker, refresh=False):
            raise DataFetchError(f"{ticker}: could not download data from Yahoo Finance (Too Many Requests)")

    at = make_app(monkeypatch, Limited(DATA))
    at = find_peers(at)
    assert not at.exception
    assert "rate-limiting" in at.error[0].value


# --------------------------------------------------------------------------------------------- screen and build

def test_build_comps_preview_and_download(app):
    at = build(find_peers(app))
    assert not at.exception and not at.error
    assert [s.value for s in at.subheader] == ["1 · Peers for Target Motors", "2 · Comps for TGT Corp (USD)",
                                               "3 · Peer-implied value of TGT Corp"]
    assert [t.label for t in at.tabs] == ["Multiples", "EV build-up", "Notes & flags"]
    mult = next(b for b in bodies(at) if "TGT (target)" in b and "EV / LTM EBITDA" in b)
    assert "Median" in mult and "Peers in statistics" in mult and 'class="bank"' in mult and "c-table-wrap" in mult
    assert 'class="target"' in mult and 'class="stats median"' in mult
    assert "PART2: dropped" in at.tabs[2].markdown[0].value
    assert at.get("download_button")[0].proto.label == "Download Excel"
    assert any(e.label == "Implied valuation by multiple (table)" for e in at.expander)
    assert any("Peer set: Auto-selected" in c for c in captions(at))


def test_the_page_shows_kpi_tiles_with_counting_numbers(app):
    at = build(find_peers(app))
    kpis = next(b for b in bodies(at) if "c-kpis" in b)
    for label in ("Market cap", "Enterprise value", "Peer median EV/LTM EBITDA", "TGT EV/LTM EBITDA"):
        assert label in plain(kpis)
    assert kpis.count("data-count=") == 4                    # all four are numbers that count up to their value
    assert 'data-suf="x"' in kpis


def test_two_charts_are_drawn(app):
    at = build(find_peers(app))
    assert len(at.get("plotly_chart")) == 3                  # scatter, multiples strip, football field


def test_add_peer_manually(app):
    at = find_peers(app, n=3)
    at.text_input[0].set_value("lux1, TGT")            # target itself is ignored
    button(at, "Add peers").click()
    at.run()
    assert not at.exception and not at.error
    assert any("4 peers selected" in c for c in captions(at))
    assert at.session_state["include"] == ["LUX1"]


def test_add_peers_manually_by_company_name(app):
    at = find_peers(app, n=3)
    assert at.text_input[0].label == "Add peers manually (company names or tickers, comma-separated)"
    at.text_input[0].set_value("luxury one, Parts Two")
    button(at, "Add peers").click()
    at.run()
    assert not at.exception and not at.error and not at.warning
    assert at.session_state["include"] == ["LUX1", "PART2"]
    assert any("peers selected" in c for c in captions(at))
    assert {"LUX1", "PART2"} <= set(ticked(at))


def test_add_peers_with_an_ambiguous_name_is_never_guessed(app):
    at = find_peers(app, n=3)
    at.text_input[0].set_value("auto")
    button(at, "Add peers").click()
    at.run()
    assert not at.exception
    assert at.session_state["include"] == []
    assert any("'auto' could mean several companies" in w.value and "AUT1" in w.value for w in at.warning)


def test_add_peers_reports_what_it_could_not_use_and_adds_the_rest(app):
    at = find_peers(app, n=3)
    at.text_input[0].set_value("nothing like this; luxury one")
    button(at, "Add peers").click()
    at.run()
    assert not at.exception
    assert at.session_state["include"] == ["LUX1"]
    assert any("'nothing like this'" in w.value for w in at.warning)


def test_resolve_peers_accepts_commas_semicolons_and_spaced_tickers(app):
    # the same lookup as the search box, applied to every entry: names, tickers, several tickers in a row
    at = find_peers(app, n=3)
    at.text_input[0].set_value("PART1 LUX1; target motors")
    button(at, "Add peers").click()
    at.run()
    assert at.session_state["include"] == ["PART1", "LUX1"]               # the target itself is left out


def test_settings_change_after_build_prompts_rebuild(app):
    at = build(find_peers(app))
    assert not at.info
    next(s for s in at.sidebar.selectbox if s.label == "Reporting currency").set_value("EUR")
    at.run()
    assert any("press **Build comps**" in i.value for i in at.info)
    build(at)
    assert at.subheader[1].value == "2 · Comps for TGT Corp (EUR)"
    assert not at.info


def test_the_sidebar_keeps_the_filters_and_settings(app):
    labels = [w.label for w in (*app.sidebar.selectbox, *app.sidebar.slider, *app.sidebar.checkbox)]
    assert labels == ["Peer region", "Smallest peer", "Largest peer", "Reporting currency",      # the selectboxes,
                      "Number of peers", "Count lease liabilities as debt"]                      # the slider, the tick box
    assert [h.value for h in app.sidebar.header] == ["Filters", "Valuation settings", "Daily comps"]
    assert any(e.label == "About this tool" for e in app.sidebar.expander)


def test_apply_filters_is_enabled_right_after_the_first_screen(monkeypatch, provider):
    # The sidebar is drawn before the request is handled in the same run: the button must not wait for
    # another interaction to become usable.
    at = find_peers(make_app(monkeypatch, provider))
    assert "selection" in at.session_state
    assert not button(at, "Apply filters").disabled


def test_apply_filters_screens_the_company_again_with_the_new_filters(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    at.run()                                                  # any further interaction redraws the sidebar
    screens = provider.screens
    assert not button(at, "Apply filters").disabled
    at.sidebar.slider[0].set_value(3)
    button(at, "Apply filters").click()
    at.run()
    assert not at.exception and not at.error
    assert provider.screens > screens and at.session_state["params"]["n_peers"] == 3
    assert at.query_params["peers"] == "3"


# --------------------------------------------------------------------------------------------- links

def test_shareable_link_builds_everything(monkeypatch):
    at = make_app(monkeypatch, query={"ticker": "tgt", "peers": "4", "ccy": "EUR", "build": "1"})
    assert not at.exception and not at.error
    assert at.subheader[1].value == "2 · Comps for TGT Corp (EUR)"
    assert at.query_params["build"] == "1" and at.query_params["ticker"] == "TGT"


def test_shareable_link_restores_the_sidebar_settings(monkeypatch):
    at = make_app(monkeypatch, query={"ticker": "TGT", "peers": "5", "band": "0.2,5", "region": "Europe",
                                      "ccy": "GBP", "leases": "0"})
    assert not at.exception and not at.error
    by_label = {w.label: w.value for w in (*at.sidebar.selectbox, *at.sidebar.slider, *at.sidebar.checkbox)}
    assert by_label["Peer region"] == "Europe" and by_label["Reporting currency"] == "GBP"
    assert by_label["Smallest peer"] == 0.2 and by_label["Largest peer"] == 5.0
    assert by_label["Number of peers"] == 5 and by_label["Count lease liabilities as debt"] is False
    assert at.query_params["region"] == "Europe" and at.query_params["leases"] == "0"


def test_a_bad_link_never_breaks_the_page(monkeypatch):
    at = make_app(monkeypatch, query={"ticker": "TGT", "peers": "many", "band": "x", "region": "Mars", "ccy": "ZZZ"})
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Target Motors"
    assert at.query_params["region"] == "Global" and at.query_params["ccy"] == "USD"


# --------------------------------------------------------------------------------------------- daily comps

def test_daily_comps_section(monkeypatch, tmp_path):
    class Runner:
        def __call__(self, ticker, out, wl):
            if ticker == "BAD":
                return False, "rate limited"
            out.write_bytes((APP.parent / "snapshots/latest/AAPL_comps.xlsx").read_bytes())
            return True, "ok"

    R.refresh(R.Watchlist(("AAPL", "BAD")), tmp_path, date(2026, 12, 14), Runner(), lambda s: None)
    at = make_app(monkeypatch)
    assert not at.exception
    assert any(h.value == "Daily comps" for h in at.sidebar.header)
    assert any("Latest refresh" in c.value for c in at.sidebar.caption)
    assert [b.proto.label for b in at.sidebar.get("download_button")] == ["AAPL"]
    assert any("Not available today: BAD" in c.value for c in at.sidebar.caption)


def test_daily_comps_section_before_first_refresh(app):
    assert any("No automated refresh has run yet" in c.value for c in app.sidebar.caption)


# --------------------------------------------------------------------------------------------- case study

def test_case_study_button_opens_the_company_with_the_peer_set_toggle(monkeypatch):
    import comps.reference as ref
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "Classified as an automaker, priced as luxury.", ("LUX1",),
                       "Target — auto vs luxury peers")
    monkeypatch.setattr(ref, "peer_overrides", lambda: {"TGT": cur})
    at = make_app(monkeypatch)
    label = "Case study: Target — auto vs luxury peers"
    assert [b.key for b in at.button if b.label == label] == ["case_TGT"]     # one button, on the landing page
    assert not at.sidebar.button or label not in [b.label for b in at.sidebar.button]
    next(b for b in at.button if b.label == label).click()
    at.run()
    assert not at.exception and not at.error
    assert at.subheader[0].value == "1 · Peers for Target Motors"
    assert at.session_state["peer_set"] == "auto"             # opens on the automatic screen ...
    toggle = at.get("button_group")[0]                        # ... with the curated set one click away
    assert [o.content for o in toggle.proto.options] == ["Auto-selected", "Luxury peers (curated)"]


def test_one_case_study_button_per_curated_set(monkeypatch):
    import comps.reference as ref
    from comps.reference import CuratedPeers

    sets = {"TGT": CuratedPeers("TGT", "Luxury peers", "r", ("LUX1",), "Case A"),
            "AUT1": CuratedPeers("AUT1", "Other peers", "r", ("AUT2",), "Case B"),
            "AUT2": CuratedPeers("AUT2", "No case", "r", ("AUT1",), None)}
    monkeypatch.setattr(ref, "peer_overrides", lambda: sets)
    at = make_app(monkeypatch)
    assert sorted(b.key for b in at.button if b.key and b.key.startswith("case_")) == ["case_AUT1", "case_TGT"]


# --------------------------------------------------------------------------------------------- robustness

def test_app_starts_and_screens_when_the_description_vectors_cannot_be_loaded(monkeypatch):
    """Streamlit Cloud only downloads the vectors; if that fails the screen must still work (D-051)."""
    import comps.peers.embeddings as E

    monkeypatch.setattr(E, "_download", lambda url, path, timeout=60: False)
    monkeypatch.setattr(E, "EMBEDDINGS_PATH", Path("/nonexistent/embeddings.npz"))
    assert E.load_descriptions(Path("/nonexistent/embeddings.npz")) is None
    at = find_peers(make_app(monkeypatch))
    assert not at.exception and not at.error
    assert any("Business-description similarity unavailable" in w for w in banners(at, "caution"))
    assert any("4 peers selected" in c for c in captions(at))


def test_no_exception_on_any_path(monkeypatch):
    """Landing, screen, build, ambiguous name, unknown name, failed screen, rebuild, link."""
    paths = []
    at = make_app(monkeypatch)
    paths.append(("landing", at))
    paths.append(("ambiguous", ask(make_app(monkeypatch), "auto")))
    paths.append(("unknown name", ask(make_app(monkeypatch), "zzz qqq")))
    paths.append(("unknown ticker", ask(make_app(monkeypatch), "NOPE")))
    at = ask(make_app(monkeypatch), "TGT")
    paths.append(("screen", at))
    paths.append(("built", build(at)))
    paths.append(("link", make_app(monkeypatch, query={"ticker": "TGT", "build": "1"})))
    paths.append(("junk link", make_app(monkeypatch, query={"ticker": "!!", "build": "1", "set": "<b>x"})))
    for name, run in paths:
        assert not run.exception, name


# --------------------------------------------------------------------------------------------- value section

@pytest.fixture
def valued(monkeypatch):
    at = make_app(monkeypatch, VariedProvider(DATA))
    return build(find_peers(at))


def test_value_section_shows_the_target_card(valued):
    at = valued
    assert not at.exception and not at.error
    assert at.subheader[2].value == "3 · Peer-implied value of TGT Corp"
    card = plain(card_html(at))
    assert "Peer-implied price" in card and "Peer-implied:" in card
    assert "Not a forecast or a recommendation" in card
    assert re.search(r"\+\d+\.\d% upside", card)                   # peers' EV/EBITDA is lower than the target's
    assert all(w in card for w in ("Low", "Mid", "High"))
    assert "c-tp-warn" not in card_html(at)                        # an OK check: no warning in the card
    assert any(b.count("<table") == 1 and "Weight" in b and "Status" in b for b in bodies(at))   # used / left out
    assert any(c.startswith("Cross-check used by the comparability check") for c in captions(at))


def test_the_card_price_equals_the_blend_computed_from_the_result(valued):
    from comps.calc.target_price import target_price

    tp = target_price(valued.session_state["run"].result)
    assert card_price(valued) == pytest.approx(tp.mid, abs=0.005)
    assert tp.mid != pytest.approx(tp.current)                     # the stub really gives an upside


def test_weights_start_equal_and_add_up_to_100(valued):
    w = weight_inputs(valued)
    assert len(w) == 6 and len({round(v, 1) for v in w.values()}) == 1
    assert abs(sum(w.values()) - 100) <= 0.5
    assert "Sum of weights: 100%" in captions(valued)
    assert any(c.startswith("Equal weights: ") for c in captions(valued))
    assert all(re.fullmatch(r"w_[a-z_]+_\d+_\d+", n.key) for n in valued.number_input)


def test_changing_a_weight_keeps_the_sum_at_100_and_moves_the_price(valued):
    at = valued
    before = card_price(at)
    weight_input(at, "EV / LTM EBITDA").set_value(50.0)
    at.run()
    assert not at.exception and not at.error
    w = weight_inputs(at)
    assert w["EV / LTM EBITDA (%)"] == 50.0
    others = [v for k, v in w.items() if k != "EV / LTM EBITDA (%)"]
    assert all(v == pytest.approx(10.0, abs=0.1) for v in others)       # the rest share what is left, equally
    assert abs(sum(w.values()) - 100) <= 0.5
    assert "Sum of weights: 100%" in captions(at)
    assert any(c.startswith("Custom weights: ") and "EV / LTM EBITDA 50%" in c for c in captions(at))
    assert not any(c.startswith("Equal weights: ") for c in captions(at))
    assert card_price(at) > before                                       # EV / EBITDA implies the highest price


def test_changing_a_weight_rescales_the_others_in_proportion(valued):
    at = valued
    weight_input(at, "P / E LTM").set_value(0.0)
    at.run()
    weight_input(at, "EV / LTM EBITDA").set_value(40.0)
    at.run()
    w = weight_inputs(at)
    assert w["P / E LTM (%)"] == 0.0                                      # a zero stays zero when others change
    assert w["EV / LTM EBITDA (%)"] == 40.0 and abs(sum(w.values()) - 100) <= 0.5
    custom = next(c for c in captions(at) if c.startswith("Custom weights"))
    assert "EV / LTM EBITDA 40%" in custom and "P / E LTM" not in custom       # a zero weight leaves the blend
    table = plain(next(b for b in bodies(at) if "Weight" in b and "Status" in b))
    assert "weight set to 0%" in table


def test_equal_weights_button_resets_the_weights_and_the_price(valued):
    at = valued
    start = card_price(at)
    weight_input(at, "EV / LTM EBITDA").set_value(50.0)
    at.run()
    assert card_price(at) != pytest.approx(start)
    button(at, "Equal weights").click()
    at.run()
    assert not at.exception
    w = weight_inputs(at)
    assert len({round(v, 1) for v in w.values()}) == 1 and abs(sum(w.values()) - 100) <= 0.5
    assert card_price(at) == pytest.approx(start)
    assert any(c.startswith("Equal weights: ") for c in captions(at))


def test_the_excel_file_follows_the_weights(valued):
    from io import BytesIO

    from openpyxl import load_workbook

    at = valued
    equal = at.session_state["xlsx"]
    weight_input(at, "EV / LTM EBITDA").set_value(50.0)
    at.run()
    custom = at.session_state["xlsx"]
    assert custom[0] != equal[0] and custom[1] != equal[1]               # rebuilt for the new weights
    assert "Implied Valuation" in load_workbook(BytesIO(custom[1])).sheetnames


def test_multiples_used_and_left_out_table(valued):
    table = next(b for b in bodies(valued) if "Weight" in b and "Status" in b)
    text = plain(table)
    assert "EV / LTM EBITDA" in text and "used" in text and "17%" in text
    assert "left out: " in text                                            # the NTM EBITDA / EBIT multiples have no data


def test_bank_target_is_valued_on_pe_only(monkeypatch):
    at = make_app(monkeypatch, BankProvider(DATA))
    at = build(find_peers(at))
    assert not at.exception and not at.error
    w = weight_inputs(at)
    assert sorted(w) == ["P / E LTM (%)", "P / E NTM (%)"] and all(v == 50.0 for v in w.values())
    assert "Bank or insurer: only P/E is used, as in the comparability check." in captions(at)
    kpis = plain(next(b for b in bodies(at) if "c-kpis" in b))
    assert "Peer median P/E NTM" in kpis and "EV/EBITDA" not in kpis       # the headline multiple is P/E too
    table = plain(next(b for b in bodies(at) if "Weight" in b and "Status" in b))
    assert "enterprise-value multiple: not meaningful for a bank or insurer" in table


def test_target_card_without_a_usable_multiple_says_nm(monkeypatch):
    import comps.calc.target_price as tpm

    at = make_app(monkeypatch, VariedProvider(DATA))
    monkeypatch.setattr(tpm, "candidates", lambda result, min_peers=3: ([], []))     # no multiple gives a price
    at = build(find_peers(at))
    assert not at.exception
    assert "NM" in plain(card_html(at)) and "No multiple gives a valid price" in plain(card_html(at))
    assert not weight_inputs(at)


# --------------------------------------------------------------------------------------------- comparability

def test_comparability_warning_is_inside_the_target_card_for_caution_and_poor(monkeypatch):
    for level in (CAUTION, POOR):
        monkeypatch.setattr(pipeline, "assess_comps", verdict(level, [("margin", f"reason for {level}")]))
        at = build(find_peers(make_app(monkeypatch)))
        assert not at.exception and not at.error
        card = card_html(at)
        assert f"c-tp-warn is-{level}" in card and f"Comparability: {level}." in card
        assert card.index("c-tp-warn") < card.index("</section>")          # inside the card, not next to it


def test_no_warning_in_the_card_when_the_check_is_ok(monkeypatch):
    monkeypatch.setattr(pipeline, "assess_comps", verdict(OK))
    at = build(find_peers(make_app(monkeypatch)))
    assert not at.exception and "c-tp-warn" not in card_html(at)


def test_banner_levels(monkeypatch, provider):
    texts = {}
    for level in (POOR, CAUTION, OK):
        monkeypatch.setattr(pipeline, "assess_comps", verdict(level, [("margin", f"reason for {level}")] * (level != OK)))
        at = build(find_peers(make_app(monkeypatch, provider, alternatives=True)))
        assert not at.exception
        texts[level] = (banners(at, "poor"), banners(at, "caution"), captions(at))
        assert not at.error                                  # the verdict is a banner, never an exception box
    errors, warnings, _ = texts[POOR]
    assert len(errors) == 1 and "reason for poor" in errors[0] and "Other peer sets are available" in errors[0]
    assert INDUSTRY_LABEL in errors[0] and PROFILE_LABEL in errors[0]
    errors, warnings, _ = texts[CAUTION]
    assert not errors and sum("reason for caution" in w for w in warnings) == 1
    errors, warnings, caps = texts[OK]
    assert not errors and not any("Comparability" in w for w in warnings)
    assert any(c.endswith("Comparability check: The peer set looks comparable to the target on the measures "
                          "checked.") for c in caps)


def test_old_sanity_warning_is_gone(monkeypatch, provider):
    at = build(find_peers(make_app(monkeypatch, provider, alternatives=True)))
    assert not any("market price" in w.lower() for w in banners(at))
    assert any("Comparability check" in c for c in captions(at))      # one quiet line, a check was made


# --------------------------------------------------------------------------------------------- peer sets

def test_peer_set_control_lists_auto_then_the_alternatives(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider, alternatives=True))
    assert not at.exception and not at.error
    assert [o.content for o in control(at).proto.options] == [AUTO_LABEL, INDUSTRY_LABEL, PROFILE_LABEL]
    assert any("Companies ranked by one similarity score" in c for c in captions(at))
    assert any(c.endswith("Margins and growth: in line with the target.") for c in captions(at))


def test_no_control_without_alternatives_or_a_curated_set(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider))
    assert not at.exception and not at.get("button_group")
    assert not any("Companies ranked by one similarity score" in c for c in captions(at))


def test_switching_set_does_not_screen_again_and_changes_the_ticked_peers(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider, alternatives=True))
    auto_peers = ticked(at)
    screens = provider.screens
    pick(at, INDUSTRY_LABEL)
    assert not at.exception and not at.error
    assert provider.screens == screens                        # same screen, only re-ranked
    option = at.session_state["set_option"]
    assert option.key == "industry" and at.session_state["peer_set"] == "industry"
    assert ticked(at) == list(option.tickers) != auto_peers
    assert any("How the industry set was built." in c for c in captions(at))
    assert at.query_params["set"] == "industry"
    pick(at, AUTO_LABEL)
    assert provider.screens == screens and ticked(at) == auto_peers and at.query_params["set"] == "auto"


def test_the_sets_table_shows_the_rule_column_for_an_alternative(monkeypatch, provider):
    from comps.ui.view import candidates_frame

    at = find_peers(make_app(monkeypatch, provider, alternatives=True))
    pick(at, PROFILE_LABEL)
    option = at.session_state["set_option"]
    frame = candidates_frame(at.session_state["selection"], 4, at.session_state["base_chosen"], option)
    assert list(frame["Ticker"][:4]) == list(option.tickers) and frame["Use"][:4].all()
    assert frame.columns[-2] == "Profile fit (0-1)" and frame["Profile fit (0-1)"][:4].notna().all()
    assert frame["Profile fit (0-1)"][4:].isna().all()        # peers outside the set have no rule value
    assert "Profile fit (0-1)" not in candidates_frame(at.session_state["selection"], 4).columns


def test_banner_names_the_other_sets_after_an_alternative_build(monkeypatch, provider):
    monkeypatch.setattr(pipeline, "assess_comps", verdict(CAUTION, [("growth", "growth gap")]))
    at = find_peers(make_app(monkeypatch, provider, alternatives=True))
    pick(at, INDUSTRY_LABEL)
    build(at)
    banner = next(w for w in banners(at, "caution") if "growth gap" in w)
    assert f"{AUTO_LABEL}, {PROFILE_LABEL}" in banner and INDUSTRY_LABEL not in banner
    assert at.session_state["run"].peer_set.key == "industry"
    assert any(c.startswith(f"Peer set: {INDUSTRY_LABEL} ·") for c in captions(at))
    assert at.query_params["build"] == "1" and at.query_params["set"] == "industry"


def test_automatic_build_records_its_set(monkeypatch, provider):
    at = build(find_peers(make_app(monkeypatch, provider, alternatives=True)))
    run = at.session_state["run"]
    assert run.peer_set.key == "auto" and [o.key for o in run.alternatives] == ["industry", "profile"]
    assert any(c.startswith(f"Peer set: {AUTO_LABEL} ·") for c in captions(at))


def test_hand_edited_list_is_a_custom_list(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider, alternatives=True))
    pick(at, INDUSTRY_LABEL)
    at.text_input[0].set_value("part1")
    button(at, "Add peers").click()                           # adds a peer: now different from the set
    at.run()
    assert not at.exception and not at.error
    assert any("Custom list (edited)" in c and "started from Same industry" in c for c in captions(at))
    build(at)
    run = at.session_state["run"]
    assert run.peer_set is None and "PART1" in [p.ticker for p in run.result.peers]
    assert any(c.startswith("Peer set: custom list (edited) ·") for c in captions(at))
    assert at.session_state["peer_set"] == "industry"          # the control still shows where it started


def test_unticking_a_peer_makes_a_custom_list_too(monkeypatch, provider):
    at = find_peers(make_app(monkeypatch, provider, alternatives=True))
    key = f"peers_editor_{at.session_state['editor_version']}"
    at.session_state[key] = {"edited_rows": {0: {"Use": False}}, "added_rows": [], "deleted_rows": []}
    at.run()
    assert any("Custom list (edited)" in c for c in captions(at))
    build(at)
    assert at.session_state["run"].peer_set is None


def test_link_round_trip_for_an_alternative(monkeypatch, provider):
    at = make_app(monkeypatch, provider, alternatives=True,
                  query={"ticker": "TGT", "peers": "4", "set": "profile", "build": "1"})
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
    at = make_app(monkeypatch, provider, query={"ticker": "TGT", "peers": "4", "set": "profile"})
    assert not at.exception and not at.error
    assert at.session_state["peer_set"] == "auto"
    note = [i.value for i in at.info if "'profile' is not available for TGT" in i.value]
    assert note and "showing the automatic set" in note[0] and "available: auto, industry" in note[0]


def test_link_with_a_junk_set_also_falls_back_with_a_note(monkeypatch, provider):
    at = make_app(monkeypatch, provider, query={"ticker": "TGT", "peers": "4", "set": "nonsense"})
    assert at.session_state["peer_set"] == "auto"
    assert any("'nonsense' is not available" in i.value for i in at.info)


def test_link_asking_for_a_curated_set_the_company_lacks_says_so(monkeypatch, provider):
    at = make_app(monkeypatch, provider, query={"ticker": "TGT", "peers": "4", "set": "curated"})
    assert at.session_state["peer_set"] == "auto"
    assert any("no hand-picked peer set for TGT" in i.value for i in at.info)


def test_note_disappears_once_the_user_picks_a_set(monkeypatch, provider):
    at = make_app(monkeypatch, provider, alternatives=True, query={"ticker": "TGT", "peers": "4", "set": "nonsense"})
    assert any("not available" in i.value for i in at.info)
    pick(at, INDUSTRY_LABEL)
    assert not any("not available" in i.value for i in at.info)


def test_curated_set_and_alternatives_share_one_control(monkeypatch, provider):
    import comps.reference as ref
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "Priced as luxury.", ("LUX1",), None)
    monkeypatch.setattr(ref, "peer_overrides", lambda: {"TGT": cur})
    at = find_peers(make_app(monkeypatch, provider, alternatives=True))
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


def test_offline_demo_without_company_directory(monkeypatch):
    def offline():
        raise OSError("directory offline")

    monkeypatch.setattr(pipeline, "default_services", offline)
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not at.exception and "€142.16" in visible_text(at)
    pick(at, "Curated luxury")
    assert not at.exception and "€199.99" in visible_text(at)


def test_failed_build_offers_no_unverified_download(monkeypatch):
    from comps.data.fetch import DataFetchError

    class Incomplete(FullStub):
        def fetch(self, ticker, refresh=False):
            raise DataFetchError("incomplete financials")

    at = build(find_peers(make_app(monkeypatch, provider=Incomplete(DATA))))
    assert "incomplete financials" in at.error[0].value
    assert any("No verified snapshot" in line for line in captions(at))
    assert "run" not in at.session_state and not at.get("download_button")


def test_401_keeps_peer_editor_and_build_without_live_calls(monkeypatch, tmp_path):
    from tests.test_recorded import make_recording
    make_recording(tmp_path)

    class Refused(FullStub):
        def screen(self, ticker, refresh=False):
            return None

        def failure_reason(self, ticker):
            return "HTTP 401 Invalid Crumb"

        def fetch(self, ticker, refresh=False):
            raise AssertionError("A recorded build must stay offline")

    at = find_peers(make_app(monkeypatch, provider=Refused(DATA)))
    assert not at.exception and not at.error
    assert "Stale snapshot" in visible_text(at)
    build(at)
    assert not at.exception and not at.error
    assert at.session_state["run"].result.target.ticker == "TGT"
    assert any(b.proto.label == "Download Excel" for b in at.get("download_button"))
