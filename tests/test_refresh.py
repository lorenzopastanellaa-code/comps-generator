"""Daily refresh: watchlist, retries, snapshot folders, latest/ copy, pruning, workflow file (offline)."""

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from comps import refresh as R

ROOT = Path(__file__).resolve().parents[1]
WL = R.Watchlist(("RACE.MI", "AAPL", "BAD"), peers=5, currency="EUR", keep_days=30, retry_delay_seconds=7)


class FakeRunner:
    """Writes a fake workbook; tickers in `fail` fail `times` times."""

    def __init__(self, fail=(), times=2):
        self.fail, self.times, self.calls = set(fail), times, []

    def __call__(self, ticker, out, wl):
        self.calls.append(ticker)
        if ticker in self.fail and self.calls.count(ticker) <= self.times:
            return False, f"error: {ticker}: Too Many Requests"
        out.write_bytes(f"xlsx {ticker} {out.parent.name}".encode())
        return True, "ok"


def run(tmp_path, runner, today=date(2026, 12, 14), wl=WL):
    sleeps = []
    m = R.refresh(wl, tmp_path, today, runner, sleeps.append)
    return m, sleeps


# --- watchlist ----------------------------------------------------------------------------------

def test_repo_watchlist():
    from comps.ui.view import DEFAULT_TICKER

    wl = R.load_watchlist(ROOT / "watchlist.yaml")
    listed = yaml.safe_load((ROOT / "watchlist.yaml").read_text())["tickers"]
    assert list(wl.tickers) == [str(t).upper() for t in listed]            # the file, cleaned, in its own order
    assert len(wl.tickers) == len(set(wl.tickers)) >= 1
    assert wl.tickers[0] == DEFAULT_TICKER == "ULVR.L"                     # the landing-page preview needs this one
    assert (wl.peers, wl.currency, wl.keep_days, wl.retry_delay_seconds) == (10, "USD", 30, 60)


def test_watchlist_cleaning_and_defaults(tmp_path):
    p = tmp_path / "w.yaml"
    p.write_text("tickers:\n  - race.mi\n  - ' AAPL '\n  - RACE.MI\n")
    wl = R.load_watchlist(p)
    assert wl.tickers == ("RACE.MI", "AAPL") and wl.peers == 10 and wl.currency == "USD"


@pytest.mark.parametrize("text", ["tickers: []", "tickers: AAPL", "", "tickers: [AAPL]\npeers: 0",
                                  "tickers: [AAPL]\nkeep_days: 0"])
def test_watchlist_invalid(tmp_path, text):
    p = tmp_path / "w.yaml"
    p.write_text(text)
    with pytest.raises(ValueError):
        R.load_watchlist(p)


def test_file_name():
    assert R.file_name("RACE.MI") == "RACE.MI_comps.xlsx"
    assert R.file_name("M&M.NS") == "M&M.NS_comps.xlsx"
    assert R.file_name("A/B C") == "A_B_C_comps.xlsx"


def test_summary_name_is_the_workbook_name_with_a_json_extension():
    assert R.summary_name("RACE.MI") == "RACE.MI_comps.json"
    assert R.summary_name("M&M.NS") == "M&M.NS_comps.json"
    assert R.summary_name("A/B C") == "A_B_C_comps.json"                   # same cleaning as the workbook
    for t in ("ULVR.L", "7203.T", "X Y"):
        assert R.summary_name(t) == Path(R.file_name(t)).with_suffix(".json").name


def _write_summary(snapshots, ticker, text):
    folder = snapshots / R.LATEST
    folder.mkdir(parents=True, exist_ok=True)
    (folder / R.summary_name(ticker)).write_text(text)


def test_load_summary_reads_the_latest_file(tmp_path):
    data = {"ticker": "ULVR.L", "median_ev_ebitda": 12.5, "peers": [{"ticker": "A", "ev_ebitda": 11.0}]}
    _write_summary(tmp_path, "ULVR.L", json.dumps(data))
    assert R.load_summary("ULVR.L", tmp_path) == data


def test_load_summary_missing_file_or_folder_is_none(tmp_path):
    assert R.load_summary("ULVR.L", tmp_path) is None                      # no latest/ folder at all
    _write_summary(tmp_path, "AAPL", json.dumps({"ticker": "AAPL"}))
    assert R.load_summary("ULVR.L", tmp_path) is None                      # latest/ exists, this ticker does not
    assert R.load_summary("AAPL", tmp_path) == {"ticker": "AAPL"}


@pytest.mark.parametrize("text", ["{not json", "", "[1, 2]", '"text"', "null", "{}", '{"ticker": ""}', '{"name": "x"}'])
def test_load_summary_unreadable_or_without_a_ticker_is_none(tmp_path, text):
    _write_summary(tmp_path, "ULVR.L", text)
    assert R.load_summary("ULVR.L", tmp_path) is None


def test_load_summary_only_looks_in_latest(tmp_path):
    day = tmp_path / "2026-12-14"
    day.mkdir()
    (day / R.summary_name("ULVR.L")).write_text(json.dumps({"ticker": "ULVR.L"}))
    assert R.load_summary("ULVR.L", tmp_path) is None


def test_refresh_copies_the_summary_next_to_the_workbook_into_latest(tmp_path):
    class WithSummary(FakeRunner):
        def __call__(self, ticker, out, wl):
            ok = super().__call__(ticker, out, wl)
            if ticker != "AAPL":                                           # AAPL's run wrote no summary
                out.with_suffix(".json").write_text(json.dumps({"ticker": ticker, "run": out.parent.name}))
            return ok

    run(tmp_path, WithSummary())
    assert R.load_summary("RACE.MI", tmp_path) == {"ticker": "RACE.MI", "run": "2026-12-14"}
    assert R.load_summary("AAPL", tmp_path) is None
    # a ticker removed from the watchlist takes its summary with it
    run(tmp_path, WithSummary(), today=date(2026, 12, 15), wl=R.Watchlist(("AAPL",)))
    assert R.load_summary("RACE.MI", tmp_path) is None
    assert not (tmp_path / "latest" / R.summary_name("RACE.MI")).exists()


# --- refresh ------------------------------------------------------------------------------------

def test_all_ok_writes_dated_and_latest(tmp_path):
    m, sleeps = run(tmp_path, FakeRunner())
    day, latest = tmp_path / "2026-12-14", tmp_path / "latest"
    for t in WL.tickers:
        assert (day / R.file_name(t)).exists()
        assert (latest / R.file_name(t)).read_bytes() == (day / R.file_name(t)).read_bytes()
    assert sleeps == []
    assert m["date"] == "2026-12-14" and m["currency"] == "EUR" and m["peers"] == 5
    assert all(r == {"status": "ok", "file": R.file_name(t), "as_of": "2026-12-14", "attempts": 1, "error": None}
               for t, r in m["tickers"].items())
    assert json.loads((latest / "manifest.json").read_text()) == m == json.loads((day / "manifest.json").read_text())


def test_retry_once_then_success(tmp_path):
    runner = FakeRunner(fail={"AAPL"}, times=1)
    m, sleeps = run(tmp_path, runner)
    assert runner.calls == ["RACE.MI", "AAPL", "AAPL", "BAD"]
    assert sleeps == [7]                                     # waited before the retry
    assert m["tickers"]["AAPL"]["status"] == "ok" and m["tickers"]["AAPL"]["attempts"] == 2


def test_failure_is_logged_and_others_continue(tmp_path, capsys):
    runner = FakeRunner(fail={"BAD"})
    m, sleeps = run(tmp_path, runner)
    bad = m["tickers"]["BAD"]
    assert bad["status"] == "failed" and bad["attempts"] == 2 and "Too Many Requests" in bad["error"]
    assert bad["file"] is None and not (tmp_path / "latest" / R.file_name("BAD")).exists()
    assert m["tickers"]["RACE.MI"]["status"] == m["tickers"]["AAPL"]["status"] == "ok"
    out = capsys.readouterr().out
    assert "[BAD] attempt 1 failed" in out and "[BAD] FAILED after 2 attempts" in out


def test_failed_ticker_keeps_previous_latest_file_as_stale(tmp_path):
    run(tmp_path, FakeRunner(), today=date(2026, 12, 14))
    m, _ = run(tmp_path, FakeRunner(fail={"AAPL"}), today=date(2026, 12, 15))
    aapl = m["tickers"]["AAPL"]
    assert aapl["status"] == "stale" and aapl["as_of"] == "2026-12-14" and aapl["error"]
    assert (tmp_path / "latest" / R.file_name("AAPL")).read_bytes() == b"xlsx AAPL 2026-12-14"
    assert (tmp_path / "latest" / R.file_name("RACE.MI")).read_bytes() == b"xlsx RACE.MI 2026-12-15"


def test_removed_ticker_leaves_latest(tmp_path):
    run(tmp_path, FakeRunner())
    run(tmp_path, FakeRunner(), today=date(2026, 12, 15), wl=R.Watchlist(("AAPL",)))
    assert sorted(p.name for p in (tmp_path / "latest").glob("*.xlsx")) == ["AAPL_comps.xlsx"]


def test_prune_keeps_last_30_days(tmp_path):
    for d in ["2026-11-14", "2026-11-15", "2026-12-01", "not-a-date"]:
        (tmp_path / d).mkdir()
    m, _ = run(tmp_path, FakeRunner(), today=date(2026, 12, 14))
    names = sorted(p.name for p in tmp_path.iterdir())
    # 2026-11-14 is 30 days old -> removed; 2026-11-15 (29 days) kept; unrelated folders untouched
    assert names == ["2026-11-15", "2026-12-01", "2026-12-14", "latest", "not-a-date"]


def test_load_latest(tmp_path):
    assert R.load_latest(tmp_path) is None
    run(tmp_path, FakeRunner(fail={"BAD"}))
    m = R.load_latest(tmp_path)
    assert m["tickers"]["AAPL"]["path"] == tmp_path / "latest" / "AAPL_comps.xlsx"
    assert m["tickers"]["BAD"]["path"] is None


def test_main_exit_codes(tmp_path, monkeypatch):
    wl = tmp_path / "w.yaml"
    wl.write_text("tickers: [AAA, BBB]\nretry_delay_seconds: 0\n")
    calls = []

    def fake_refresh(w, snaps, today):
        calls.append((w.tickers, snaps, today))
        ok = {"status": "ok", "error": None}
        return {"date": "2026-12-14", "tickers": {"AAA": {"status": "failed", "error": "x"}, "BBB": ok}}

    monkeypatch.setattr(R, "refresh", fake_refresh)
    assert R.main(["--watchlist", str(wl), "--snapshots", str(tmp_path / "s"), "--date", "2026-12-14"]) == 0
    assert calls[0] == (("AAA", "BBB"), tmp_path / "s", date(2026, 12, 14))

    monkeypatch.setattr(R, "refresh", lambda w, s, t: {"date": "x", "tickers": {"AAA": {"status": "failed",
                                                                                        "error": "x"}}})
    assert R.main(["--watchlist", str(wl)]) == 1               # nothing refreshed -> job fails


def test_run_cli_reports_last_error_line(tmp_path, monkeypatch):
    class P:
        returncode, stdout, stderr = 1, "lots of output\n", "warning\nerror: NOPE: ticker not found\n"

    monkeypatch.setattr(R.subprocess, "run", lambda *a, **k: P())
    ok, msg = R.run_cli("NOPE", tmp_path / "x.xlsx", WL)
    assert not ok and msg == "error: NOPE: ticker not found"


def test_run_cli_asks_the_cli_for_the_summary_next_to_the_workbook(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"], seen["kwargs"] = cmd, kwargs
        Path(cmd[cmd.index("--out") + 1]).write_bytes(b"x")                # the CLI writes the workbook
        return type("P", (), {"returncode": 0, "stdout": "ok\n", "stderr": ""})()

    monkeypatch.setattr(R.subprocess, "run", fake_run)
    out = tmp_path / "RACE.MI_comps.xlsx"
    assert R.run_cli("RACE.MI", out, WL) == (True, "ok")
    cmd = seen["cmd"]
    assert cmd[1].endswith("cli.py") and cmd[2] == "RACE.MI"
    assert cmd[cmd.index("--summary-json") + 1] == str(tmp_path / "RACE.MI_comps.json")
    assert cmd[cmd.index("--out") + 1] == str(out) and "--refresh" in cmd
    assert cmd[cmd.index("--peers") + 1] == "5" and cmd[cmd.index("--currency") + 1] == "EUR"
    assert seen["kwargs"]["cwd"] == R.PROJECT_ROOT


# --- workflow file ------------------------------------------------------------------------------

def test_workflow_definition():
    wf = yaml.safe_load((ROOT / ".github/workflows/daily-refresh.yml").read_text())
    triggers = wf[True]                                    # YAML 1.1 parses the key `on` as True
    assert triggers["schedule"] == [{"cron": "30 18 * * 1-5"}]
    assert "workflow_dispatch" in triggers
    assert wf["permissions"] == {"contents": "write"}
    steps = " ".join(str(s.get("run", "")) for s in wf["jobs"]["refresh"]["steps"])
    assert "python -m comps.refresh" in steps and "git push" in steps and "Daily comps refresh" in steps


def test_snapshots_not_gitignored():
    import subprocess
    r = subprocess.run(["git", "check-ignore", "-q", "snapshots/latest/AAPL_comps.xlsx"], cwd=ROOT)
    assert r.returncode == 1                               # 1 = not ignored


@pytest.mark.parametrize("path", sorted((ROOT / ".github/workflows").glob("*.yml")), ids=lambda p: p.name)
def test_every_workflow_file_parses(path):
    """GitHub rejects a workflow file that is not valid YAML without running it (an unquoted ': '
    inside a `run:` line is enough). Every workflow must parse and have triggers and jobs."""
    wf = yaml.safe_load(path.read_text())
    assert wf.get("on", wf.get(True)), f"{path.name}: no triggers"     # YAML reads a bare `on` as True
    assert wf["jobs"]


@pytest.mark.parametrize("message", ["HTTP 401", "HTTP 403", "HTTP 404", "incomplete financials"])
def test_refresh_does_not_retry_permanent_errors(tmp_path, message):
    result, sleeps = run(tmp_path, lambda *_: (False, message))
    assert not sleeps
    assert all(item["attempts"] == 1 for item in result["tickers"].values())
