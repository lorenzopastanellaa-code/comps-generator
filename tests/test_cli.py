"""cli.py end to end with stub providers (offline)."""

import pytest
from openpyxl import load_workbook

import cli
from comps.pipeline import Services
from tests.test_pipeline import FullStub
from tests.test_select import DATA, StubFx, make_universe


@pytest.fixture
def svc():
    return Services(FullStub(DATA), StubFx(), make_universe(), None)


def test_cli_full_run(svc, tmp_path, capsys):
    out = tmp_path / "tgt.xlsx"
    code = cli.main(["tgt", "--peers", "4", "--out", str(out)], services=svc)
    text = capsys.readouterr().out
    assert code == 0
    for heading in ("TARGET Target Motors (TGT)", "EV BUILD-UP (USD millions)", "TRADING MULTIPLES",
                    "IMPLIED VALUATION", "Median", "TGT (target)", f"Saved {out}"):
        assert heading in text
    assert "PART2: dropped" in text                     # failed peer reported
    wb = load_workbook(out)
    assert wb.sheetnames == ["Comps", "Implied Valuation", "Company Data", "Notes", "Peer Selection"]


def test_cli_peers_only_writes_nothing(svc, tmp_path, capsys):
    out = tmp_path / "none.xlsx"
    assert cli.main(["TGT", "--peers", "3", "--peers-only", "--out", str(out)], services=svc) == 0
    assert "SCORE" in capsys.readouterr().out
    assert not out.exists()


def test_cli_options_flow_through(svc, tmp_path, capsys):
    out = tmp_path / "eur.xlsx"
    code = cli.main(["TGT", "--peers", "3", "--currency", "eur", "--exclude-leases", "--include", "LUX1",
                     "--exclude", "AUT1", "--band", "0.5", "2", "--no-excel", "--out", str(out)], services=svc)
    text = capsys.readouterr().out
    assert code == 0
    assert "EV BUILD-UP (EUR millions)" in text
    assert "LUX1" in text and "[manually added]" in text
    assert "AUT1 " not in text.split("TRADING MULTIPLES")[1]
    assert "Lease liabilities of" in text                   # lease exclusion flagged
    assert not out.exists()


def test_cli_errors(svc, capsys):
    assert cli.main(["NOPE"], services=svc) == 1
    assert "error:" in capsys.readouterr().err
    assert cli.main(["TGT", "--band", "2", "4"], services=svc) == 2
    assert cli.main(["TGT", "--peers", "0"], services=svc) == 2


def test_cli_help(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0
    assert "--region" in capsys.readouterr().out


# --- company name instead of a ticker (D-056) ---------------------------------------------------------

def test_cli_resolves_a_company_name(svc, capsys):
    assert cli.main(["target", "motors", "--peers", "3", "--peers-only"], services=svc) == 0
    text = capsys.readouterr().out
    assert "'target motors' -> Target Motors — TGT" in text and "TARGET Target Motors (TGT)" in text


def test_cli_lists_matches_when_the_name_is_ambiguous(svc, capsys):
    # "auto" starts the name of several companies of the same size: nothing is run
    assert cli.main(["auto", "--peers-only"], services=svc) == 3
    text = capsys.readouterr().out
    assert "Several companies match 'auto'" in text and "Auto One — AUT1" in text and "SCORE" not in text


def test_cli_suggests_on_a_typo_and_reports_no_match(svc, capsys):
    assert cli.main(["luxurry", "one", "--peers-only"], services=svc) == 3
    assert "Luxury One — LUX1" in capsys.readouterr().out
    assert cli.main(["nothing", "like", "this"], services=svc) == 1
    assert "No company or ticker matches" in capsys.readouterr().err


# --- peer sets and the comparability verdict (D-058, D-059) ---------------------------------------------------

import comps.pipeline as pipeline  # noqa: E402
from comps.calc.comparability import CAUTION, OK, POOR, ComparabilityCheck, Finding  # noqa: E402
from tests.test_pipeline import INDUSTRY_LABEL, PROFILE_LABEL, fake_alternatives  # noqa: E402


@pytest.fixture
def with_alternatives(monkeypatch):
    monkeypatch.setattr(pipeline, "build_alternatives", fake_alternatives)


def verdict(level, reasons=()):
    return lambda result, config=None, alternatives=(), related=None: ComparabilityCheck(
        level, tuple(Finding(k, k, None, None, None, level, text) for k, text in reasons), alternatives=alternatives)


def test_cli_says_which_peer_set_was_used(svc, capsys):
    assert cli.main(["TGT", "--peers", "4", "--no-excel"], services=svc) == 0
    text = capsys.readouterr().out
    assert "PEER SET USED: Auto-selected. Companies ranked by one similarity score" in text


def test_cli_alternative_peer_set(svc, with_alternatives, capsys):
    assert cli.main(["TGT", "--peers", "4", "--peer-set", "industry", "--no-excel"], services=svc) == 0
    text = capsys.readouterr().out
    assert f"PEER SET USED: {INDUSTRY_LABEL}. How the industry set was built." in text
    assert "Size closeness (0-1)" in text                     # the set's rule column
    multiples = text.split("TRADING MULTIPLES")[1]
    assert "LUX1" in multiples and "HUGE" in multiples        # the option's peers, not the automatic top 4
    assert "\nCOMPARABILITY: OK\n  The peer set looks comparable to the target on the measures checked." in text
    assert "--peer-set" not in text.split("COMPARABILITY: OK")[1]            # an OK verdict offers no other set


def test_cli_unavailable_peer_set_is_a_clean_error(svc, capsys):
    assert cli.main(["TGT", "--peers", "4", "--peer-set", "industry", "--no-excel"], services=svc) == 1
    out, err = capsys.readouterr()
    assert err.startswith("error: Peer set 'industry' is not available for TGT; available: auto (Auto-selected)")
    assert "Traceback" not in err + out and "EV BUILD-UP" not in out


def test_cli_rejects_an_unknown_peer_set_name(svc):
    with pytest.raises(SystemExit) as e:
        cli.main(["TGT", "--peer-set", "bogus"], services=svc)
    assert e.value.code == 2


def test_cli_peers_only_lists_the_sets_with_their_flags(svc, with_alternatives, capsys):
    assert cli.main(["TGT", "--peers", "4", "--peers-only"], services=svc) == 0
    text = capsys.readouterr().out
    assert "PEER SETS AVAILABLE (choose one with --peer-set)" in text
    assert "--peer-set auto" in text and f"--peer-set industry  {INDUSTRY_LABEL}: How the industry set was built." in text
    assert "--peer-set profile" in text and f"{PROFILE_LABEL}: How the profile set was built." in text
    assert "Margins and growth:" in text                      # the pre-build fit line


def test_cli_peers_only_with_an_alternative_shows_its_peers(svc, with_alternatives, capsys):
    assert cli.main(["TGT", "--peers", "4", "--peers-only", "--peer-set", "profile"], services=svc) == 0
    text = capsys.readouterr().out
    assert f"PEER SET USED: {PROFILE_LABEL}" in text and "Profile fit (0-1)" in text


def test_cli_peers_only_says_when_there_is_no_alternative(svc, capsys):
    assert cli.main(["TGT", "--peers", "4", "--peers-only"], services=svc) == 0
    assert "no alternative set differs enough" in capsys.readouterr().out


def test_cli_peers_only_lists_a_curated_set(svc, monkeypatch, capsys):
    import comps.reference as R
    from comps.reference import CuratedPeers

    cur = CuratedPeers("TGT", "Luxury peers", "Priced as luxury.", ("LUX1",), None)
    monkeypatch.setattr(R, "peer_overrides", lambda: {"TGT": cur})
    assert cli.main(["TGT", "--peers", "4", "--peers-only"], services=svc) == 0
    assert "--peer-set curated" in capsys.readouterr().out


def test_cli_comparability_block_replaces_the_sanity_warning(svc, with_alternatives, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "assess_comps", verdict(POOR, [("margin", "Margin gap of 22 points"),
                                                                 ("valuation", "Trades at 3x the median")]))
    assert cli.main(["TGT", "--peers", "4", "--no-excel"], services=svc) == 0
    text = capsys.readouterr().out
    block = text.split("COMPARABILITY: ")[1]
    assert block.startswith("POOR")
    assert "Margin gap of 22 points" in block and "Trades at 3x the median" in block
    assert f"--peer-set industry  ({INDUSTRY_LABEL})" in block and f"--peer-set profile  ({PROFILE_LABEL})" in block
    assert "--peer-set auto" not in block                     # the set in use is never offered again
    assert "WARNING" not in text


def test_cli_comparability_offers_the_automatic_set_from_an_alternative(svc, with_alternatives, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "assess_comps", verdict(CAUTION, [("growth", "Growth gap")]))
    cli.main(["TGT", "--peers", "4", "--peer-set", "profile", "--no-excel"], services=svc)
    block = capsys.readouterr().out.split("COMPARABILITY: ")[1]
    assert block.startswith("CAUTION")
    assert "--peer-set auto  (Auto-selected)" in block and "--peer-set industry" in block
    assert "--peer-set profile" not in block


def test_cli_ok_verdict_is_one_quiet_line(svc, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "assess_comps", verdict(OK))
    cli.main(["TGT", "--peers", "4", "--no-excel"], services=svc)
    block = capsys.readouterr().out.split("COMPARABILITY: ")[1]
    assert block.startswith("OK\n  The peer set looks comparable") and "--peer-set" not in block


def test_cli_hand_edited_include_keeps_the_set(svc, with_alternatives, capsys):
    # --include / --exclude act on the screen, so the labelled set is still the one used
    assert cli.main(["TGT", "--peers", "4", "--include", "LUX1", "--no-excel"], services=svc) == 0
    assert "PEER SET USED: Auto-selected" in capsys.readouterr().out


# --- peer-implied target price, hidden multiples, --weights --------------------------------------------

def _run(svc, capsys, *extra):
    code = cli.main(["TGT", "--peers", "4", "--no-excel", *extra], services=svc)
    return code, capsys.readouterr()


def test_cli_prints_the_target_price_block(svc, capsys):
    code, cap = _run(svc, capsys)
    text = cap.out
    assert code == 0
    block = text.split("TARGET PRICE (peer-implied; not a forecast or a recommendation)\n")[1]
    # every synthetic company is identical, so each multiple implies the current price of 10.00
    assert block.startswith("  Peer-implied price: 10.00 USD   (current 10.00, upside 0.0%)\n")
    assert "\n  Range: low 10.00 / mid 10.00 / high 10.00   (peers' 25th percentile / median / 75th" in block
    assert "\n  Weights: equal weights: EV / LTM Revenue 17%, EV / NTM Revenue 17%, EV / LTM EBITDA 17%, " in block
    assert "\n  Left out: EV / NTM EBITDA (not meaningful (" in block and "EV / NTM EBIT (not meaningful (" in block
    assert "Educational, not investment advice." in block
    # it comes after the implied valuation table and before the comparability verdict
    assert text.index("IMPLIED VALUATION") < text.index("TARGET PRICE") < text.index("COMPARABILITY:")
    assert "\n  Cross-check used by the comparability check: " in text


def test_cli_weights_change_the_printed_weights(svc, capsys):
    _, cap = _run(svc, capsys, "--weights", "ev_ebitda_ltm=30,pe_ltm=10")
    line = next(ln for ln in cap.out.splitlines() if ln.strip().startswith("Weights:"))
    assert line.strip() == "Weights: custom weights: EV / LTM EBITDA 75%, P / E LTM 25%"
    assert "EV / LTM Revenue (weight set to 0%)" in cap.out


def test_cli_bad_weights_exit_2_before_fetching(svc, capsys):
    for bad in ("nonsense=1", "ev_ebitda_ltm=-3", "ev_ebitda_ltm", "pe_ltm=abc"):
        code, cap = _run(svc, capsys, "--weights", bad)
        assert code == 2 and cap.err.startswith("error: ") and cap.out == ""
    assert svc.provider.calls == []                          # no market data was requested


def test_cli_hides_all_nm_columns_and_says_so_once(svc, capsys):
    _, cap = _run(svc, capsys)
    text = cap.out
    assert text.count("Not shown: EV / NTM EBITDA and EV / NTM EBIT.") == 1
    table = text.split("TRADING MULTIPLES")[1].split("IMPLIED VALUATION")[0]
    assert "EV / NTM EBITDA" in table and table.index("Not shown") > table.index("Median")   # only in the note
    assert "EV / NTM EBIT " not in table.split("Not shown")[0]
    implied = text.split("IMPLIED VALUATION")[1].split("TARGET PRICE")[0]
    assert "NTM EBITDA" not in implied
    assert ("TRADING MULTIPLES  (* above outlier cap, † captive finance or holding structure, § NTM consensus "
            "on a different basis; all excluded from the statistics)") in text


# --- --summary-json -------------------------------------------------------------------------------------------

import json  # noqa: E402
import re  # noqa: E402
from datetime import date  # noqa: E402

from tests.conftest import make_company  # noqa: E402


class VariedStub(FullStub):
    """Peers have half the target's EBITDA: the multiples, and so the implied prices, differ from the target's."""

    def fetch(self, ticker, refresh=False):
        if ticker in ("AUT3", "PART2"):
            return super().fetch(ticker, refresh)
        extra = {} if ticker == "TGT" else {"ebitda_ltm": 125.0}
        return make_company(ticker, data_date=date(2026, 12, 11), **extra)


def test_cli_summary_json_matches_the_printed_target_price_block(tmp_path, capsys):
    svc = Services(VariedStub(DATA), StubFx(), make_universe(), None)
    path = tmp_path / "summary.json"
    assert cli.main(["TGT", "--peers", "4", "--no-excel", "--summary-json", str(path)], services=svc) == 0
    text = capsys.readouterr().out
    assert f"Saved {path}" in text
    data = json.loads(path.read_text())
    block = text.split("TARGET PRICE (peer-implied; not a forecast or a recommendation)\n")[1]
    price, ccy, current = re.search(r"Peer-implied price: ([\d.,]+) (\w+)   \(current ([\d.,]+), ", block).groups()
    low, mid, high = re.search(r"Range: low ([\d.,]+) / mid ([\d.,]+) / high ([\d.,]+)", block).groups()
    tp = data["target_price"]
    assert tp["currency"] == ccy == "USD"
    assert f"{tp['mid']:,.2f}" == price == mid
    assert f"{tp['low']:,.2f}" == low and f"{tp['high']:,.2f}" == high and f"{tp['current']:,.2f}" == current
    assert tp["mid"] != pytest.approx(tp["current"])                     # a real upside, not the trivial 0%
    assert tp["upside"] == pytest.approx(tp["mid"] / tp["current"] - 1)
    assert tp["weights"] == re.search(r"Weights: (.+)", block).group(1)
    assert data["ticker"] == "TGT" and data["as_of"] == "2026-12-11" and data["currency"] == "USD"
    assert data["comparability"] == "ok"


def test_cli_summary_json_numbers_match_the_printed_multiples(tmp_path, capsys):
    svc = Services(VariedStub(DATA), StubFx(), make_universe(), None)
    path = tmp_path / "s.json"
    cli.main(["TGT", "--peers", "4", "--no-excel", "--summary-json", str(path)], services=svc)
    table = capsys.readouterr().out.split("TRADING MULTIPLES")[1].split("IMPLIED VALUATION")[0]
    data = json.loads(path.read_text())
    median_row = next(ln for ln in table.splitlines() if ln.strip().startswith("Median"))
    target_row = next(ln for ln in table.splitlines() if ln.strip().startswith("TGT (target)"))
    assert f"{data['median_ev_ebitda']:.1f}x" in median_row and f"{data['target_ev_ebitda']:.1f}x" in target_row
    assert data["median_ev_ebitda"] == pytest.approx(10.0) and data["target_ev_ebitda"] == pytest.approx(5.0)
    assert data["premium"] == pytest.approx(data["target_ev_ebitda"] / data["median_ev_ebitda"] - 1)
    assert data["n_peers"] == len([p for p in data["peers"] if p["in_stats"]]) == 3
    assert data["peers"] and all(p["ev_ebitda"] == pytest.approx(10.0) for p in data["peers"])


def test_cli_summary_json_follows_the_weights(tmp_path, capsys):
    svc = Services(VariedStub(DATA), StubFx(), make_universe(), None)
    equal, custom = tmp_path / "equal.json", tmp_path / "custom.json"
    cli.main(["TGT", "--peers", "4", "--no-excel", "--summary-json", str(equal)], services=svc)
    cli.main(["TGT", "--peers", "4", "--no-excel", "--weights", "ev_ebitda_ltm=100", "--summary-json", str(custom)],
             services=svc)
    capsys.readouterr()
    a, b = json.loads(equal.read_text())["target_price"], json.loads(custom.read_text())["target_price"]
    assert b["mid"] > a["mid"] and b["weights"] == "custom weights: EV / LTM EBITDA 100%"


def test_cli_without_summary_json_writes_no_json(svc, tmp_path, capsys):
    cli.main(["TGT", "--peers", "4", "--out", str(tmp_path / "x.xlsx")], services=svc)
    assert "Saved" in capsys.readouterr().out and not list(tmp_path.glob("*.json"))
