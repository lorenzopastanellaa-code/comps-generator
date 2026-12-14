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
    return lambda result, config=None, alternatives=(): ComparabilityCheck(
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
    assert "COMPARABILITY: OK" in text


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
