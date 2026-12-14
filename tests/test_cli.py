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
