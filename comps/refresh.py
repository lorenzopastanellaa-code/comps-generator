"""Daily refresh of the watchlist: one comps workbook per ticker, kept as dated snapshots.

    python -m comps.refresh                     # what the GitHub Actions workflow runs
    python -m comps.refresh --date 2026-12-14   # pretend it's another day (testing)

Layout written under ./snapshots/ (committed to the repo, NOT git-ignored):
    snapshots/2026-12-14/RACE.MI_comps.xlsx ... + manifest.json     one folder per run day
    snapshots/latest/RACE.MI_comps.xlsx ...     + manifest.json     what the app offers for download
    snapshots/latest/RACE.MI_comps.json ...     headline numbers of the same run (landing-page preview)

Each ticker runs `python cli.py TICKER --refresh ...` in its own process, so a crash or a data problem
in one company cannot stop the others. A failed ticker is retried once after a delay (rate limits are
usually temporary). If it still fails, `latest/` keeps the previous good file, marked as stale.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from comps.data.cache import PROJECT_ROOT

SNAPSHOTS_DIR = PROJECT_ROOT / "snapshots"
WATCHLIST_PATH = PROJECT_ROOT / "watchlist.yaml"
LATEST = "latest"
MANIFEST = "manifest.json"
DAY_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CLI_TIMEOUT_SECONDS = 20 * 60

Runner = Callable[[str, Path, "Watchlist"], tuple[bool, str]]


@dataclass(frozen=True)
class Watchlist:
    tickers: tuple[str, ...]
    peers: int = 10
    currency: str = "USD"
    keep_days: int = 30
    retry_delay_seconds: float = 60.0


def load_watchlist(path: Path | str = WATCHLIST_PATH) -> Watchlist:
    import yaml

    data = yaml.safe_load(Path(path).read_text()) or {}
    raw = data.get("tickers") or []
    if not isinstance(raw, list):
        raise ValueError(f"{path}: 'tickers' must be a list")
    tickers = tuple(dict.fromkeys(str(t).strip().upper() for t in raw if str(t).strip()))
    if not tickers:
        raise ValueError(f"{path}: no tickers")
    wl = Watchlist(
        tickers=tickers,
        peers=int(data.get("peers", 10)),
        currency=str(data.get("currency", "USD")).upper(),
        keep_days=int(data.get("keep_days", 30)),
        retry_delay_seconds=float(data.get("retry_delay_seconds", 60)),
    )
    if not 1 <= wl.peers <= 25 or wl.keep_days < 1 or wl.retry_delay_seconds < 0:
        raise ValueError(f"{path}: peers must be 1-25, keep_days >= 1, retry_delay_seconds >= 0")
    return wl


def file_name(ticker: str) -> str:
    return re.sub(r"[^A-Za-z0-9.&_-]", "_", ticker) + "_comps.xlsx"


def summary_name(ticker: str) -> str:
    """The headline numbers of the same run, as JSON (the app's landing-page preview reads it)."""
    return file_name(ticker)[:-len(".xlsx")] + ".json"


def _log_group(title: str, body: str) -> None:
    """Collapsible block in the GitHub Actions log (plain text elsewhere)."""
    print(f"::group::{title}")
    print(body.rstrip())
    print("::endgroup::")


def run_cli(ticker: str, out: Path, wl: Watchlist) -> tuple[bool, str]:
    """Run the CLI for one ticker in its own process. Returns (ok, message)."""
    cmd = [sys.executable, str(PROJECT_ROOT / "cli.py"), ticker, "--refresh", "--peers", str(wl.peers),
           "--currency", wl.currency, "--out", str(out), "--summary-json", str(out.with_suffix(".json"))]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=CLI_TIMEOUT_SECONDS, cwd=PROJECT_ROOT)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {CLI_TIMEOUT_SECONDS // 60} min"
    _log_group(f"{ticker}: cli.py output", proc.stdout + proc.stderr)
    if proc.returncode == 0 and out.exists():
        return True, "ok"
    lines = [x for x in (proc.stderr or proc.stdout).strip().splitlines() if x.strip()]
    return False, (lines[-1] if lines else f"exit code {proc.returncode}")[:300]


def read_manifest(folder: Path) -> dict | None:
    try:
        return json.loads((folder / MANIFEST).read_text())
    except (OSError, ValueError):
        return None


def prune(snapshots: Path, today: date, keep_days: int) -> list[str]:
    """Delete dated folders older than keep_days (today counts as day 1). Returns the removed names."""
    removed = []
    for d in sorted(snapshots.iterdir()) if snapshots.exists() else []:
        if d.is_dir() and DAY_DIR.match(d.name) and (today - date.fromisoformat(d.name)).days >= keep_days:
            shutil.rmtree(d)
            removed.append(d.name)
    return removed


def refresh(
    wl: Watchlist,
    snapshots: Path = SNAPSHOTS_DIR,
    today: date | None = None,
    runner: Runner = run_cli,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Refresh every ticker; never stops on a single failure. Returns the manifest written to latest/."""
    today = today or datetime.now(timezone.utc).date()
    day_dir, latest = snapshots / today.isoformat(), snapshots / LATEST
    day_dir.mkdir(parents=True, exist_ok=True)
    latest.mkdir(parents=True, exist_ok=True)
    previous = (read_manifest(latest) or {}).get("tickers", {})

    results: dict[str, dict] = {}
    for ticker in wl.tickers:
        out = day_dir / file_name(ticker)
        print(f"[{ticker}] refreshing…", flush=True)
        ok, msg = runner(ticker, out, wl)
        attempts = 1
        transient = re.search(r"timed out|timeout|too many requests|rate.?limit|HTTP (429|50[234])\b", msg, re.I)
        if not ok and transient and not re.search(r"HTTP 40[134]\b", msg):
            print(f"[{ticker}] attempt 1 failed: {msg}. Retrying in {wl.retry_delay_seconds:g}s", flush=True)
            sleep(wl.retry_delay_seconds)
            ok, msg = runner(ticker, out, wl)
            attempts = 2
        if ok:
            shutil.copy2(out, latest / file_name(ticker))
            if out.with_suffix(".json").exists():           # written by the CLI next to the workbook
                shutil.copy2(out.with_suffix(".json"), latest / summary_name(ticker))
            results[ticker] = {"status": "ok", "file": file_name(ticker), "as_of": today.isoformat(),
                               "attempts": attempts, "error": None}
            print(f"[{ticker}] ok ({attempts} attempt{'s' if attempts > 1 else ''})", flush=True)
            continue
        print(f"[{ticker}] FAILED after {attempts} attempts: {msg}", flush=True)
        prev = previous.get(ticker, {})
        if (latest / file_name(ticker)).exists() and prev.get("as_of"):
            results[ticker] = {"status": "stale", "file": file_name(ticker), "as_of": prev["as_of"],
                               "attempts": attempts, "error": msg}
        else:
            results[ticker] = {"status": "failed", "file": None, "as_of": None, "attempts": attempts,
                               "error": msg}

    # latest/ mirrors the watchlist: drop files of tickers that were removed from it
    keep = {file_name(t) for t in wl.tickers}
    for f in latest.glob("*_comps.xlsx"):
        if f.name not in keep:
            f.unlink()
            f.with_suffix(".json").unlink(missing_ok=True)

    manifest = {
        "refreshed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "date": today.isoformat(),
        "currency": wl.currency,
        "peers": wl.peers,
        "tickers": results,
    }
    text = json.dumps(manifest, indent=2) + "\n"
    (latest / MANIFEST).write_text(text)
    (day_dir / MANIFEST).write_text(text)
    removed = prune(snapshots, today, wl.keep_days)
    if removed:
        print(f"Pruned {len(removed)} snapshot folder(s) older than {wl.keep_days} days: {', '.join(removed)}")
    return manifest


def load_latest(snapshots: Path = SNAPSHOTS_DIR) -> dict | None:
    """Latest manifest with absolute file paths (for the app), or None if no refresh has run yet."""
    latest = snapshots / LATEST
    manifest = read_manifest(latest)
    if not manifest:
        return None
    for info in manifest.get("tickers", {}).values():
        path = latest / info["file"] if info.get("file") else None
        info["path"] = path if path is not None and path.exists() else None
    return manifest


def load_summary(ticker: str, snapshots: Path = SNAPSHOTS_DIR) -> dict | None:
    """Headline numbers of the latest refresh for one ticker, or None (not refreshed yet, unreadable)."""
    try:
        data = json.loads((snapshots / LATEST / summary_name(ticker)).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("ticker") else None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Refresh the comps workbooks for every ticker in watchlist.yaml.")
    p.add_argument("--watchlist", default=str(WATCHLIST_PATH))
    p.add_argument("--snapshots", default=str(SNAPSHOTS_DIR))
    p.add_argument("--date", type=date.fromisoformat, default=None, help="snapshot date (default: today, UTC)")
    p.add_argument("--retry-delay", type=float, default=None, help="override retry_delay_seconds")
    args = p.parse_args(argv)

    wl = load_watchlist(args.watchlist)
    if args.retry_delay is not None:
        wl = Watchlist(wl.tickers, wl.peers, wl.currency, wl.keep_days, args.retry_delay)
    manifest = refresh(wl, Path(args.snapshots), args.date)

    print("\nSUMMARY " + manifest["date"])
    for t, r in manifest["tickers"].items():
        print(f"  {t:<10} {r['status']:<7} {r['error'] or ''}")
    ok = sum(r["status"] == "ok" for r in manifest["tickers"].values())
    print(f"  {ok}/{len(manifest['tickers'])} refreshed")
    return 0 if ok else 1          # fail the job only if NOTHING could be refreshed


if __name__ == "__main__":
    sys.exit(main())
