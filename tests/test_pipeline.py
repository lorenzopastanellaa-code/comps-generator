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


# --- peer sets: the automatic list and the alternatives (D-059) ---------------------------------------------

from comps.calc.comparability import CAUTION, OK, POOR, ComparabilityCheck, Finding  # noqa: E402
from comps.peers.alternatives import PeerSetOption  # noqa: E402
import comps.pipeline as pipeline  # noqa: E402
from comps.pipeline import AUTO_SET_LABEL, choose_peer_set, same_peers  # noqa: E402

INDUSTRY_LABEL, PROFILE_LABEL = "Same industry, closest size", "Similar margins and growth"


def fake_alternatives(selection, n, max_sets=2):
    """Stand-in for build_alternatives on the tiny test universe (it has too few companies for a real one):
    an 'industry' set made of the lowest-scored candidates and a 'profile' set in alphabetical order, so
    both differ from the automatic top n. Same shape as the real options."""
    c = selection.candidates
    out = []
    for key, label, order, value_label in (
            ("industry", INDUSTRY_LABEL, list(c.index[::-1]), "Size closeness (0-1)"),
            ("profile", PROFILE_LABEL, sorted(c.index), "Profile fit (0-1)")):
        tickers = tuple(order[:n])
        frame = c.loc[list(tickers)].copy()
        frame["rule_value"] = [round(1 - 0.1 * i, 2) for i in range(len(tickers))]
        out.append(PeerSetOption(key, label, f"How the {key} set was built.", tickers, frame, value_label))
    return out[:max_sets]


@pytest.fixture
def with_alternatives(monkeypatch):
    monkeypatch.setattr(pipeline, "build_alternatives", fake_alternatives)


def run_set(peer_set, **kw):
    return run_comps("TGT", max_peers=4, peer_config=PeerConfig(min_peers=3, top_n=4), provider=FullStub(DATA),
                     fx_provider=StubFx(), universe=make_universe(), peer_set=peer_set, **kw)


def test_peer_sets_accept_the_alternative_keys():
    assert {"default", "auto", "curated", "industry", "profile"} <= set(pipeline.PEER_SETS)
    assert pipeline.resolve_curated("TGT", "industry") is None       # alternatives use the automatic screen


def test_automatic_run_records_its_peer_set_and_the_alternatives(with_alternatives):
    run = run_set("default")
    assert run.peer_set.key == "auto" and run.peer_set.tickers == tuple(run.selection.top(4).index)
    assert [o.key for o in run.alternatives] == ["industry", "profile"]
    assert run.other_sets == (("industry", INDUSTRY_LABEL), ("profile", PROFILE_LABEL))
    assert run.comparability.alternatives == (INDUSTRY_LABEL, PROFILE_LABEL)


def test_alternative_run_uses_that_options_tickers(with_alternatives):
    run = run_set("industry")
    assert run.peer_set.key == "industry"
    wanted = run.peer_set.tickers
    got = [p.ticker for p in run.result.peers] + [t for t in run.failures]
    assert sorted(got) == sorted(wanted) and wanted != tuple(run.selection.top(4).index)
    # the banner names the sets to switch to: the automatic list and the other alternative, never this one
    assert run.other_sets == (("auto", AUTO_SET_LABEL), ("profile", PROFILE_LABEL))
    assert run.comparability.alternatives == (AUTO_SET_LABEL, PROFILE_LABEL)


def test_unavailable_alternative_is_a_value_error_naming_the_available_ones():
    with pytest.raises(ValueError) as e:                # the tiny universe offers no alternative
        run_set("industry")
    assert "not available for TGT" in str(e.value) and "auto (Auto-selected)" in str(e.value)


def test_unavailable_alternative_names_the_alternatives_that_exist(monkeypatch):
    monkeypatch.setattr(pipeline, "build_alternatives", lambda s, n, max_sets=2: fake_alternatives(s, n)[:1])
    with pytest.raises(ValueError) as e:
        run_set("profile")
    assert f"industry ({INDUSTRY_LABEL})" in str(e.value) and "profile (" not in str(e.value)


def test_unknown_peer_set_is_rejected():
    with pytest.raises(ValueError):
        run_set("nonsense")


def test_explicit_list_has_no_peer_set_and_no_other_sets_to_offer():
    run = build_from_tickers("TGT", ["PART1", "LUX1"], provider=FullStub(DATA), fx_provider=StubFx())
    assert run.peer_set is None and run.alternatives == () and run.other_sets == ()


def test_hand_edited_list_is_not_credited_to_a_set(with_alternatives):
    run = run_set("industry")
    opt = run.peer_set
    assert same_peers(opt, list(reversed(opt.tickers))) is opt          # order does not matter
    assert same_peers(opt, list(opt.tickers)[:-1]) is None               # a peer unticked = hand edit
    assert same_peers(opt, [*opt.tickers, "ADDED"]) is None
    assert same_peers(None, ["X"]) is None
    edited = build_from_tickers("TGT", list(opt.tickers)[:-1], provider=FullStub(DATA), fx_provider=StubFx(),
                                peer_set=same_peers(opt, list(opt.tickers)[:-1]), alternatives=run.alternatives)
    edited.selection = run.selection
    assert edited.peer_set is None
    assert ("auto", AUTO_SET_LABEL) in edited.other_sets and len(edited.other_sets) == 3   # all sets on offer


def test_export_alternatives_always_match_the_sets_on_screen(with_alternatives):
    def keys(run):
        return [o.key for o in run.export_options()["alternatives"]]

    auto = run_set("default")
    assert keys(auto) == [k for k, _ in auto.other_sets] == ["industry", "profile"]
    alt = run_set("industry")
    assert keys(alt) == [k for k, _ in alt.other_sets] == ["auto", "profile"]
    opt = alt.peer_set
    edited = build_from_tickers("TGT", list(opt.tickers)[:-1], provider=FullStub(DATA), fx_provider=StubFx(),
                                peer_set=None, alternatives=alt.alternatives)
    edited.selection = alt.selection
    assert keys(edited) == [k for k, _ in edited.other_sets] == ["auto", "industry", "profile"]
    bare = build_from_tickers("TGT", ["PART1", "LUX1"], provider=FullStub(DATA), fx_provider=StubFx())
    assert keys(bare) == [k for k, _ in bare.other_sets] == []


def test_export_automatic_entry_has_the_requested_number_of_peers(with_alternatives):
    # The alternative in use may be longer or shorter than n; the automatic entry must still be the top n.
    run = run_set("industry")
    run.peer_set = PeerSetOption(run.peer_set.key, run.peer_set.label, run.peer_set.how, run.peer_set.tickers[:2],
                                 run.peer_set.frame.iloc[:2], run.peer_set.value_label)
    auto = run.export_options()["alternatives"][0]
    assert auto.key == "auto" and auto.tickers == tuple(run.selection.top(4).index) and len(auto.tickers) == 4


def test_comparability_is_one_verdict_with_the_implied_price_check_inside(monkeypatch):
    seen = {}

    def fake_assess(result, config=None, alternatives=(), related=None):
        seen["alternatives"] = alternatives
        seen["related"] = related
        return ComparabilityCheck(CAUTION, (), alternatives=alternatives)

    monkeypatch.setattr(pipeline, "assess_comps", fake_assess)
    monkeypatch.setattr(pipeline, "build_alternatives", fake_alternatives)
    run = run_set("profile")
    assert run.comparability.level == CAUTION
    assert seen["alternatives"] == (AUTO_SET_LABEL, INDUSTRY_LABEL)
    assert seen["related"] == dict(run.selection.related)      # the screen's ownership links are handed on


def test_choose_peer_set_on_a_real_screen():
    from tests.test_alternatives import make_selection, universe_rows

    sel = make_selection(universe_rows())
    auto, alts = choose_peer_set(sel, "default", 10)
    assert auto.key == "auto" and {o.key for o in alts} == {"industry", "profile"}
    ind, _ = choose_peer_set(sel, "industry", 10, alts)
    assert ind.key == "industry" and ind.tickers != auto.tickers
    assert choose_peer_set(sel, "curated", 10, alts)[0].key == "auto"      # the curated screen made the list
    with pytest.raises(ValueError, match="not available"):
        choose_peer_set(sel, "industry", 10, ())


def test_refresh_command_still_uses_the_automatic_set():
    import comps.refresh as refresh_module
    import inspect

    assert "--peer-set" not in inspect.getsource(refresh_module)          # the daily refresh never chooses a set


# --- the comparability verdict uses the ownership links of the peer screen (D-065) --------------------------

def _run_with_related(related):
    """A finished run whose screen recorded `related` (peers the user kept although they are not independent)."""
    from types import SimpleNamespace

    from comps.calc.multiples import build_comps
    from comps.pipeline import CompsRun

    # Peers report different revenue, so only the screen's link (not the table itself) can flag one.
    peers = [make_company(f"P{i}", revenue_ltm=1260.0 + 37 * i, ebitda_ltm=0.2 * (1260.0 + 37 * i),
                          revenue_ntm=1.1 * (1260.0 + 37 * i)) for i in range(5)]
    result = build_comps(peers, make_company("TGT"))
    selection = None if related is None else SimpleNamespace(related=related)
    return CompsRun(result, selection)


def test_comparability_passes_the_screens_related_links_to_the_check():
    run = _run_with_related({"P2": "listed subsidiary of the target (added by hand)"})
    check = run.comparability
    own = next(f for f in check.findings if f.key == "ownership")
    assert check.level == CAUTION
    assert "P2 (listed subsidiary of the target (added by hand))" in own.text


def test_comparability_ignores_related_links_for_companies_not_in_the_table():
    check = _run_with_related({"GONE": "parent of the target"}).comparability
    assert not any(f.key == "ownership" for f in check.findings)


def test_comparability_without_a_screen_has_no_related_links():
    check = _run_with_related(None).comparability          # an explicit ticker list: no selection behind it
    assert check.level == OK
    assert not any(f.key == "ownership" for f in check.findings)


def test_comparability_hands_related_to_the_check_unchanged_or_none(monkeypatch):
    seen = []

    def fake_assess(result, config=None, alternatives=(), related=None):
        seen.append(related)
        return ComparabilityCheck(OK, ())

    monkeypatch.setattr(pipeline, "assess_comps", fake_assess)
    links = {"P2": "parent of the target"}
    _run_with_related(links).comparability
    _run_with_related(None).comparability
    assert seen == [links, None]


# --- progress messages -------------------------------------------------------------------------------------

def test_build_from_tickers_reports_progress_in_order_ending_at_n_of_n():
    lines = []
    run = build_from_tickers("TGT", ["PART1", "LUX1", "AUT3"], "USD", provider=FullStub(DATA),
                             fx_provider=StubFx(), progress=lines.append)
    total = 4                                           # three peers plus the target
    assert lines[0] == f"Fetching financials 0/{total}…"
    fetching = [x for x in lines if x.startswith("Fetching financials")]
    assert fetching[-1] == f"Fetching financials {total}/{total}…"      # also counts the peer that failed
    assert fetching == [f"Fetching financials {i}/{total}…" for i in range(total + 1)]
    assert lines[-1] == "Converting currencies and computing multiples…"
    assert lines.index(lines[-1]) > lines.index(fetching[-1])
    assert "AUT3" in run.failures


def test_progress_callback_does_not_change_the_result():
    args = ("TGT", ["PART1", "LUX1"], "USD")
    quiet = build_from_tickers(*args, provider=FullStub(DATA), fx_provider=StubFx())
    loud = build_from_tickers(*args, provider=FullStub(DATA), fx_provider=StubFx(), progress=lambda _t: None)
    assert [p.ticker for p in quiet.result.peers] == [p.ticker for p in loud.result.peers]
    assert quiet.result.stats == loud.result.stats
    assert quiet.failures == loud.failures


def test_progress_is_called_from_the_calling_thread():
    import threading

    threads = set()
    build_from_tickers("TGT", ["PART1", "LUX1"], "USD", provider=FullStub(DATA), fx_provider=StubFx(),
                       progress=lambda _t: threads.add(threading.get_ident()))
    assert threads == {threading.get_ident()}
