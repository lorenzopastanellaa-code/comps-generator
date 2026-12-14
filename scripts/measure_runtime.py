#!/usr/bin/env python
"""Runtime measurements for the Global Trading Comps Generator (p50 / p95 per screen).

Three sub-commands, one tool, so the same numbers can be re-taken locally and on the live site:

  local   engine timings, no browser. Phases (run any subset, results are merged into --json):
            startup  load universe / description vectors / build name index (once, fresh process)
            warm     select_peers for the 32 benchmark companies, 3 passes, market-data cache warm,
                     with the split stage 1 (pool, no market data) / market-data screening / scoring
            switch   build_alternatives + assess_screen on the finished screens (peer-set switch)
            build    run_comps (screen + financials + FX + multiples), warm, 3 passes
            cold     select_peers with an EMPTY cache (live Yahoo calls), few companies, paused
            resolve  NameIndex.resolve for 20 typical queries (run it last, in its own process)
  live    drive the Streamlit app in headless Chromium (works for localhost and Community Cloud)
  report  render runtime.md from runtime.json (+ optional browser / live JSON)

Examples (from the repo root, inside .venv, HF_HOME=$PWD/cache/hf):
  python scripts/measure_runtime.py local --phases startup,warm,switch,build --json benchmark/results/step4/runtime.json
  python scripts/measure_runtime.py local --phases cold --json benchmark/results/step4/runtime.json
  python scripts/measure_runtime.py local --phases resolve --json benchmark/results/step4/runtime.json
  PLAYWRIGHT_BROWSERS_PATH=$PWD/.venv/ms-playwright python scripts/measure_runtime.py live \
      --url http://localhost:8793 --tickers ULVR.L AAPL RACE.MI --out /tmp/browser.json
  python scripts/measure_runtime.py report --json benchmark/results/step4/runtime.json \
      --md benchmark/results/step4/runtime.md --browser-json /tmp/browser.json

The market-data cache is never modified: warm / build phases work on a copy of it (sqlite backup),
the cold phase on an empty temporary file. Nothing in the repo is edited; timing hooks are installed at
run time by wrapping module-level functions in this process only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JSON = ROOT / "benchmark" / "results" / "step4" / "runtime.json"
DEFAULT_MD = ROOT / "benchmark" / "results" / "step4" / "runtime.md"
DEFAULT_SCRATCH = Path("/private/tmp/claude-501/s/534769008015/scratchpad/step4rt")
N_PEERS = 10
RESOLVE_QUERIES = [
    "apple", "AAPL", "ferrari", "porsche", "unilever", "ULVR.L", "lvmh", "nestle", "samsung electronics",
    "toyota", "sap", "shell", "microsft", "tesla", "novo nordisk", "hsbc", "alibaba", "volkswagen",
    "coca cola", "bnp paribas",
]
RATE_LIMIT_RE = re.compile(r"too many requests|rate.?limit|429", re.I)


# ------------------------------------------------------------------------------------------ helpers

def summ(values) -> dict:
    """n / min / p50 / p95 / max / mean of a list of seconds (p95 by linear interpolation)."""
    v = np.asarray([x for x in values if x is not None], dtype=float)
    if v.size == 0:
        return {"n": 0}
    return {"n": int(v.size), "min": float(v.min()), "p50": float(np.percentile(v, 50)),
            "p95": float(np.percentile(v, 95)), "max": float(v.max()), "mean": float(v.mean())}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, default=str))


def machine_info() -> dict:
    cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    mem = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout.strip()
    vers = {}
    for mod in ("pandas", "numpy", "yfinance", "streamlit", "playwright"):
        try:
            vers[mod] = __import__(mod).__version__ if mod != "playwright" else \
                __import__("importlib.metadata").metadata.version("playwright")
        except Exception:
            vers[mod] = None
    return {"platform": platform.platform(), "cpu": cpu or platform.processor(), "cores": os.cpu_count(),
            "ram_gb": round(int(mem) / 2**30, 1) if mem.isdigit() else None,
            "python": platform.python_version(), "packages": vers,
            "measured_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def reference_tickers() -> list[str]:
    import yaml
    data = yaml.safe_load((ROOT / "benchmark" / "reference_peers.yaml").read_text())
    return list(data["companies"].keys())


# ----------------------------------------------------------------------------------- engine plumbing

class CountingCache:
    """Wraps comps.data.cache.Cache and counts lookups (a miss = a live Yahoo call follows) and writes."""

    def __new__(cls, path, ttl=None):
        from comps.data.cache import DEFAULT_TTL, Cache

        class _Counting(Cache):
            def __init__(self, p, t):
                super().__init__(p, t)
                self.lock = threading.Lock()
                self.reset()

            def reset(self):
                self.hits = self.misses = self.writes = 0
                self.miss_keys: list[str] = []

            def get(self, key, *a, **k):
                val = super().get(key, *a, **k)
                with self.lock:
                    if val is None:
                        self.misses += 1
                        self.miss_keys.append(key)
                    else:
                        self.hits += 1
                return val

            def set(self, key, value):
                with self.lock:
                    self.writes += 1
                super().set(key, value)

        return _Counting(path, DEFAULT_TTL if ttl is None else ttl)


class SelectTimer:
    """Times the stages of comps.peers.select.select_peers by wrapping three module-level functions
    (select_peers looks them up as globals, so no source edit is needed)."""

    def __init__(self):
        import comps.peers.select as sel
        self.sel, self.marks, self.pool_n = sel, {}, None
        self._orig = {n: getattr(sel, n) for n in ("build_target", "build_pool", "_screen_many")}
        t = self

        def build_target(*a, **k):
            t.marks["target_start"] = time.perf_counter()
            try:
                return t._orig["build_target"](*a, **k)
            finally:
                t.marks["target_end"] = time.perf_counter()

        def build_pool(*a, **k):
            t.marks["pool_start"] = time.perf_counter()
            try:
                pool = t._orig["build_pool"](*a, **k)
                t.pool_n = len(pool.symbols)
                return pool
            finally:
                t.marks["pool_end"] = time.perf_counter()

        def screen_many(*a, **k):
            t.marks["screen_start"] = time.perf_counter()
            try:
                return t._orig["_screen_many"](*a, **k)
            finally:
                t.marks["screen_end"] = time.perf_counter()

        sel.build_target, sel.build_pool, sel._screen_many = build_target, build_pool, screen_many

    def timed_select(self, ticker, config, **kw):
        self.marks, self.pool_n = {}, None
        t0 = time.perf_counter()
        selection = self.sel.select_peers(ticker, config, **kw)
        t1 = time.perf_counter()
        m = self.marks
        split = {
            "total_s": t1 - t0,
            "target_s": m["target_end"] - t0,                         # market-data call(s) for the target
            "stage1_s": m["screen_start"] - m["target_end"],          # region/size pre-filter + pool: no market data
            "pool_build_s": m["pool_end"] - m["pool_start"],          # of which: build_pool alone
            "screen_fetch_s": m["screen_end"] - m["screen_start"],    # stage 2a: market data for the pool
            "scoring_s": t1 - m["screen_end"],                        # stage 2b: dedupe, scoring, ranking
            "pool_size": self.pool_n,
        }
        return selection, split


def copy_cache(src: Path, dst: Path) -> None:
    """Consistent copy of the live sqlite cache (sqlite backup API, safe while another process writes)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    s, d = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30), sqlite3.connect(dst)
    with d:
        s.backup(d)
    s.close()
    d.close()


def cache_state(path: Path) -> dict:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    rows = con.execute("SELECT substr(key,1,6), count(*), min(stored_at), max(stored_at) FROM cache GROUP BY 1").fetchall()
    con.close()
    oldest = min((r[2] for r in rows), default=None)
    return {"entries_by_prefix": {r[0]: r[1] for r in rows}, "oldest_entry_utc": oldest,
            "newest_entry_utc": max((r[3] for r in rows), default=None)}


def make_services(cache):
    from comps.data.fetch import YFinanceProvider
    from comps.data.fx import YFinanceFxProvider
    return YFinanceProvider(cache), YFinanceFxProvider(cache)


def peer_config():
    from comps import pipeline
    return pipeline.peer_config_for(N_PEERS)          # what app.py builds for the default "10 peers"


# -------------------------------------------------------------------------------------------- phases

def phase_startup(ctx) -> dict:
    """Process start-up costs, each once, in this (fresh) process, in the order app.py triggers them."""
    out = {}
    t0 = time.perf_counter()
    from comps import pipeline  # noqa: F401  (imports pandas, yfinance, numpy: the biggest import cost)
    out["import_pipeline_s"] = time.perf_counter() - t0
    from comps.peers.embeddings import load_descriptions
    from comps.peers.search import NameIndex
    from comps.peers.universe import load_universe
    t0 = time.perf_counter(); universe = load_universe(); out["load_universe_s"] = time.perf_counter() - t0
    out["universe_companies"] = int(len(universe.companies))
    t0 = time.perf_counter(); desc = load_descriptions(); out["load_descriptions_s"] = time.perf_counter() - t0
    out["descriptions_loaded"] = desc is not None
    t0 = time.perf_counter(); ni = NameIndex(universe); out["build_name_index_s"] = time.perf_counter() - t0
    out["name_index_size"] = len(ni)
    out["total_startup_s"] = sum(out[k] for k in ("load_universe_s", "load_descriptions_s", "build_name_index_s"))
    out["note"] = ("Measured once in a fresh process; the parquet / npz files were in the OS page cache "
                   "(read before). A truly cold disk read, or a re-download of the files, is slower.")
    ctx["universe"], ctx["descriptions"] = universe, desc
    return out


def ensure_loaded(ctx):
    if "universe" not in ctx:
        from comps.peers.embeddings import load_descriptions
        from comps.peers.universe import load_universe
        ctx["universe"], ctx["descriptions"] = load_universe(), load_descriptions()


def phase_warm(ctx, args) -> dict:
    ensure_loaded(ctx)
    scratch = Path(args.scratch)
    cache_copy = scratch / "warm_cache.sqlite"
    copy_cache(Path(args.cache), cache_copy)
    cache = CountingCache(cache_copy)
    provider, fx = make_services(cache)
    timer, cfg, hooks = SelectTimer(), peer_config(), YfHooks.install()
    tickers = reference_tickers()
    rows, sels = [], {}
    for p in range(1, args.passes + 1):
        for t in tickers:
            cache.reset(); hooks.reset()
            try:
                sel, split = timer.timed_select(t, cfg, universe=ctx["universe"], provider=provider,
                                                fx_provider=fx, curated=None, descriptions=ctx["descriptions"])
            except Exception as exc:
                rows.append({"ticker": t, "pass": p, "error": f"{type(exc).__name__}: {exc}"})
                continue
            sels[t] = sel
            rows.append({"ticker": t, "pass": p, **split, "cache_hits": cache.hits, "cache_misses": cache.misses,
                         "cache_writes": cache.writes, "yahoo_downloads": hooks.calls, "n_candidates_scored": int(len(sel.candidates))})
        print(f"warm pass {p} done", flush=True)
    ctx["selections"], ctx["cache_copy"] = sels, cache_copy
    ok = [r for r in rows if "error" not in r]
    clean = [r for r in ok if r["yahoo_downloads"] == 0 and r["cache_writes"] == 0]
    keys = ("total_s", "target_s", "stage1_s", "pool_build_s", "screen_fetch_s", "scoring_s")
    stats = lambda rs: {k: summ([r[k] for r in rs]) for k in keys}
    return {
        "config": {"peers": N_PEERS, "region": "Global", "size_band": list(cfg.size_band), "workers": cfg.workers,
                   "max_screen": cfg.max_screen, "passes": args.passes, "companies": len(tickers)},
        "cache_state_before": cache_state(cache_copy),
        "screens": rows,
        "n_screens": len(ok), "n_errors": len(rows) - len(ok),
        "n_fully_warm": len(clean), "n_with_live_calls": len(ok) - len(clean),
        "summary_fully_warm": stats(clean),
        "summary_all_screens": stats(ok),
        "summary_by_pass": {p: summ([r["total_s"] for r in clean if r["pass"] == p]) for p in range(1, args.passes + 1)},
        "slowest": sorted(({"ticker": r["ticker"], "pass": r["pass"], "total_s": r["total_s"],
                            "yahoo_downloads": r["yahoo_downloads"]} for r in ok), key=lambda r: -r["total_s"])[:5],
        "screens_with_live_calls": [{"ticker": r["ticker"], "pass": r["pass"], "yahoo_downloads": r["yahoo_downloads"],
                                     "cache_writes": r["cache_writes"], "total_s": r["total_s"]} for r in ok if r not in clean],
    }


def phase_switch(ctx, args) -> dict:
    """Peer-set switch: the alternatives are built once per screen (build_alternatives), the comparability
    line (assess_screen) is evaluated for the peer set the user ticks. Both only re-rank screened candidates."""
    from comps import pipeline
    from comps.calc.comparability import assess_screen
    sels = ctx.get("selections")
    if not sels:
        raise SystemExit("switch needs the warm phase in the same invocation (it re-uses the finished screens)")
    reps = args.reps
    alt_t, cmp_t, opt_t, rows = [], [], [], []
    for t, sel in sels.items():
        for _ in range(reps):
            t0 = time.perf_counter(); alts = pipeline.peer_set_options(sel, N_PEERS)[1]; alt_t.append(time.perf_counter() - t0)
        n_alt = len(alts)
        sets = [("auto", sel.top(N_PEERS).index.tolist())] + [(o.key, list(o.tickers)) for o in alts]
        tgt = sel.target.screening
        for key, tick in sets:
            for _ in range(reps):
                t0 = time.perf_counter()
                frame = sel.candidates.loc[[x for x in tick if x in sel.candidates.index]]
                assess_screen(tgt.ebitda_margin, tgt.revenue_growth, frame)
                cmp_t.append(time.perf_counter() - t0)
        for _ in range(reps):
            t0 = time.perf_counter()
            for o in alts:
                pipeline.choose_peer_set(sel, o.key, N_PEERS, alts)
            opt_t.append((time.perf_counter() - t0) / max(1, n_alt))
        rows.append({"ticker": t, "alternatives_available": n_alt, "keys": [o.key for o in alts]})
    return {"reps_per_company": reps,
            "build_alternatives_incl_auto_option": summ(alt_t),
            "switch_to_alternative_choose_peer_set": summ(opt_t),
            "assess_screen_comparability_line": summ(cmp_t),
            "companies_with_alternatives": sum(1 for r in rows if r["alternatives_available"]),
            "per_company": rows}


def phase_build(ctx, args) -> dict:
    """run_comps = screen + financials + FX + multiples. Pass 0 primes the (copied) cache for peers whose full
    financials were never downloaded and is reported apart; passes 1..N are warm."""
    from comps import pipeline
    ensure_loaded(ctx)
    scratch = Path(args.scratch)
    cache_copy = ctx.get("cache_copy") or (scratch / "warm_cache.sqlite")
    if not cache_copy.exists():
        copy_cache(Path(args.cache), cache_copy)
    cache = CountingCache(cache_copy)
    provider, fx = make_services(cache)
    cfg, tickers, rows, stop = peer_config(), reference_tickers(), [], None
    # patch yfinance so a rate limit is noticed even though the engine swallows it
    hooks = YfHooks.install()
    for p in range(0, args.passes + 1):
        for t in tickers:
            cache.reset(); hooks.reset()
            t0 = time.perf_counter()
            try:
                run = pipeline.run_comps(t, max_peers=N_PEERS, peer_config=cfg, provider=provider, fx_provider=fx,
                                         universe=ctx["universe"], descriptions=ctx["descriptions"])
                err = None
                n_peers = len(run.result.peers)
            except Exception as exc:
                err, n_peers = f"{type(exc).__name__}: {exc}", None
            dt = time.perf_counter() - t0
            errors = list(hooks.errors)
            rows.append({"ticker": t, "pass": p, "total_s": dt, "yahoo_downloads": hooks.calls,
                         "cache_writes": cache.writes, "n_peers_built": n_peers, "error": err,
                         "yf_errors": errors[:3]})
            if any(RATE_LIMIT_RE.search(e) for e in errors) or (err and RATE_LIMIT_RE.search(err)):
                stop = f"rate limit seen in pass {p} at {t}; build phase stopped (partial)"
                break
        print(f"build pass {p} done", flush=True)
        if stop:
            break
    warm = [r for r in rows if r["pass"] >= 1 and not r["error"] and r["yahoo_downloads"] == 0 and r["cache_writes"] == 0]
    prime = [r for r in rows if r["pass"] == 0]
    return {"config": {"peers": N_PEERS, "passes_warm": args.passes, "companies": len(tickers)},
            "partial": stop, "builds": rows,
            "prime_pass_0": {"total": summ([r["total_s"] for r in prime if not r["error"]]),
                             "builds_needing_live_calls": sum(1 for r in prime if r["yahoo_downloads"]),
                             "yahoo_downloads": sum(r["yahoo_downloads"] for r in prime),
                             "errors": [{"ticker": r["ticker"], "error": r["error"]} for r in prime if r["error"]]},
            "warm_fully_cached": summ([r["total_s"] for r in warm]),
            "warm_all_incl_live_calls": summ([r["total_s"] for r in rows if r["pass"] >= 1 and not r["error"]]),
            "n_warm_builds_with_live_calls": sum(1 for r in rows if r["pass"] >= 1 and not r["error"] and (r["yahoo_downloads"] or r["cache_writes"])),
            "n_build_errors": sum(1 for r in rows if r["pass"] >= 1 and r["error"]),
            "slowest_warm": sorted(({"ticker": r["ticker"], "pass": r["pass"], "total_s": r["total_s"]}
                                    for r in warm), key=lambda r: -r["total_s"])[:5]}


class YfHooks:
    """Counts live Yahoo downloads (yfinance Ticker.info accesses) and records their exceptions. The engine
    turns those exceptions into 'no data', so a rate limit would otherwise go unnoticed."""
    calls = 0
    errors: list = []
    installed = False

    @classmethod
    def reset(cls):
        cls.calls, cls.errors = 0, []

    @classmethod
    def install(cls):
        import yfinance as yf
        if cls.installed:
            return cls
        orig = yf.Ticker.info.fget

        def info(self):
            cls.calls += 1
            try:
                return orig(self)
            except Exception as exc:
                cls.errors.append(f"{type(exc).__name__}: {exc}")
                raise
        yf.Ticker.info = property(info)
        cls.installed = True
        return cls


def phase_cold(ctx, args) -> dict:
    """select_peers with an EMPTY cache: every market-data lookup is a live Yahoo call (up to 150 + target + FX).
    A second pass over the same company (cache now filled by the first) is recorded as the in-process warm contrast."""
    ensure_loaded(ctx)
    scratch = Path(args.scratch)
    tmp = scratch / "cold_cache.sqlite"
    results, partial, cfg = [], None, peer_config()
    hooks = YfHooks.install()
    tickers = args.cold_tickers
    timer = SelectTimer()
    for i, t in enumerate(tickers):
        if tmp.exists():
            tmp.unlink()                                       # EMPTY cache for every cold company
        cache = CountingCache(tmp)
        provider, fx = make_services(cache)
        hooks.reset()
        row = {"ticker": t}
        try:
            sel, split = timer.timed_select(t, cfg, universe=ctx["universe"], provider=provider, fx_provider=fx,
                                            curated=None, descriptions=ctx["descriptions"])
            row.update(split)
            row.update({"yahoo_downloads": hooks.calls, "cache_writes": cache.writes,
                        "failed_lookups": len(hooks.errors), "n_candidates_scored": int(len(sel.candidates)),
                        "yf_errors": list(hooks.errors)[:5]})
            cache.reset(); hooks.reset()
            _, again = timer.timed_select(t, cfg, universe=ctx["universe"], provider=provider, fx_provider=fx,
                                          curated=None, descriptions=ctx["descriptions"])
            row["same_company_second_run_s"] = again["total_s"]
            row["second_run_yahoo_downloads"] = hooks.calls
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
            row["yf_errors"] = list(hooks.errors)[:5]
        results.append(row)
        print(f"cold {t}: {row.get('total_s', row.get('error'))}", flush=True)
        limited = any(RATE_LIMIT_RE.search(e) for e in row.get("yf_errors", [])) or RATE_LIMIT_RE.search(row.get("error", "") or "")
        if limited:
            partial = f"Yahoo rate limit after {t} ({i + 1} of {len(tickers)} companies measured); cold test stopped"
            break
        if row.get("failed_lookups", 0) > 0.2 * max(1, row.get("yahoo_downloads", 1)):
            partial = (f"{t}: {row['failed_lookups']} of {row['yahoo_downloads']} Yahoo downloads raised an error "
                       "(likely throttling or unknown tickers); cold test stopped")
            break
        if i < len(tickers) - 1:
            time.sleep(args.pause)
    good = [r for r in results if "total_s" in r]
    return {"config": {"companies_requested": tickers, "pause_between_s": args.pause, "peers": N_PEERS,
                       "cache": "empty temporary sqlite file, recreated for every company; market data AND FX both cold"},
            "partial": partial, "screens": results,
            "total": summ([r["total_s"] for r in good]),
            "screen_fetch": summ([r["screen_fetch_s"] for r in good]),
            "second_run_same_process": summ([r["same_company_second_run_s"] for r in good if "same_company_second_run_s" in r])}


def phase_resolve(ctx, args) -> dict:
    """NameIndex.resolve for typical queries. Run last and in its own process so it reflects comps/peers/search.py
    as it is on disk at that moment (the file's sha256 and mtime are recorded)."""
    from comps.peers import search as search_mod
    from comps.peers.search import NameIndex
    ensure_loaded(ctx)
    sp = Path(search_mod.__file__)
    state = {"file": str(sp.relative_to(ROOT)), "sha256": hashlib.sha256(sp.read_bytes()).hexdigest()[:16],
             "mtime_utc": datetime.fromtimestamp(sp.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
             "bytes": sp.stat().st_size}
    t0 = time.perf_counter(); ni = NameIndex(ctx["universe"]); build_s = time.perf_counter() - t0
    first, rows, samples = [], [], []
    for q in RESOLVE_QUERIES:
        times, res = [], None
        for r in range(args.reps):
            t0 = time.perf_counter(); res = ni.resolve(q); times.append(time.perf_counter() - t0)
        first.append(times[0]); samples += times
        rows.append({"query": q, "first_call_s": times[0], "median_s": float(np.median(times)),
                     "outcome": getattr(res, "kind", None) or getattr(res, "status", None) or type(res).__name__})
    return {"search_py_state": state, "name_index_build_s_this_process": build_s, "queries": len(RESOLVE_QUERIES),
            "reps_per_query": args.reps, "all_calls": summ(samples), "first_call_per_query": summ(first),
            "per_query": rows}


# ------------------------------------------------------------------------------------------ local cmd

def cmd_local(args) -> None:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    Path(args.scratch).mkdir(parents=True, exist_ok=True)
    out = load_json(Path(args.json))
    out.setdefault("meta", {})
    out["meta"].update(machine_info())
    phases = [p.strip() for p in args.phases.split(",") if p.strip()]
    ctx: dict = {}
    for ph in phases:
        print(f"== phase {ph}", flush=True)
        if ph == "startup":
            out["startup"] = phase_startup(ctx)
            extra = []
            for i in range(args.startup_repeats - 1):          # more fresh processes, to show the spread
                tmp = Path(args.scratch) / f"startup_{i}.json"
                subprocess.run([sys.executable, __file__, "local", "--phases", "startup", "--json", str(tmp),
                                "--scratch", args.scratch, "--startup-repeats", "1"], check=True, capture_output=True)
                extra.append(load_json(tmp)["startup"])
            if extra:
                runs = [out["startup"]] + extra
                out["startup"]["repeat_fresh_processes"] = {
                    k: [r[k] for r in runs] for k in ("load_universe_s", "load_descriptions_s", "build_name_index_s", "total_startup_s")}
        elif ph == "warm":
            out["warm"] = phase_warm(ctx, args)
        elif ph == "switch":
            out["switch"] = phase_switch(ctx, args)
        elif ph == "build":
            out["build"] = phase_build(ctx, args)
        elif ph == "cold":
            out["cold"] = phase_cold(ctx, args)
        elif ph == "resolve":
            out["resolve"] = phase_resolve(ctx, args)
        else:
            raise SystemExit(f"unknown phase {ph}")
        save_json(Path(args.json), out)           # keep partial results if a later phase dies
    print(f"saved {args.json}")


# --------------------------------------------------------------------------------------------- live

WAKE = "Yes, get this app back up"


def app_frame(page, timeout=300):
    """The frame holding the app: Community Cloud wraps it in an iframe and may show a wake-up button first."""
    t0, woke = time.time(), False
    while time.time() - t0 < timeout:
        for f in page.frames:
            try:
                if f.get_by_role("heading", name="Global Trading Comps").first.is_visible():
                    return f, woke
                b = f.get_by_role("button", name=WAKE).first
                if b.is_visible():
                    b.click()
                    woke = True
            except Exception:
                pass
        page.wait_for_timeout(250)
    raise TimeoutError("app did not load")


def wait_text(frame, text, timeout=420):
    frame.get_by_text(text, exact=False).first.wait_for(state="visible", timeout=timeout * 1000)


def box(frame):
    return frame.get_by_role("textbox", name="Company or ticker")


def one_run(ctx, url, ticker, timeout) -> dict:
    """Fresh page (= fresh Streamlit session, so no stale heading can satisfy the wait), one ticker end to end."""
    row = {"ticker": ticker}
    page = ctx.new_page()
    try:
        t0 = time.perf_counter()
        page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
        frame, woke = app_frame(page, timeout)
        row["first_load_s"], row["woke_sleeping_app"] = time.perf_counter() - t0, woke
        box(frame).fill(ticker)
        t1 = time.perf_counter()
        box(frame).press("Enter")
        try:
            heading = frame.get_by_text(re.compile(r"1 · Peers for")).first
            heading.wait_for(state="visible", timeout=timeout * 1000)
        except Exception:
            row["note"] = "heading not seen after Enter; trying the Find peers button"
            frame.get_by_role("button", name="Find peers").click()
            heading = frame.get_by_text(re.compile(r"1 · Peers for")).first
            heading.wait_for(state="visible", timeout=timeout * 1000)
        row["screen_s"] = time.perf_counter() - t1
        row["heading"] = heading.inner_text().strip()[:80]
        btn = frame.get_by_role("button", name="Build comps")
        btn.wait_for(state="visible", timeout=60_000)
        if frame.get_by_text("2 · Comps for", exact=False).first.is_visible():
            row["warning"] = "a '2 · Comps for' heading was already visible before the click; build time unreliable"
        t2 = time.perf_counter()
        btn.click()
        wait_text(frame, "2 · Comps for", timeout)
        row["build_s"] = time.perf_counter() - t2
        row["build_heading"] = frame.get_by_text("2 · Comps for", exact=False).first.inner_text().strip()[:80]
    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0][:160]}"
    finally:
        page.close()
    return row


def cmd_live(args) -> None:
    from playwright.sync_api import sync_playwright
    runs = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
        for rep in range(1, args.repeats + 1):
            for t in args.tickers:
                row = one_run(ctx, args.url, t, args.timeout)
                row["run"] = rep
                runs.append(row)
                print(json.dumps(row), flush=True)
                time.sleep(args.pause)
        browser.close()
    ok = lambda key, rep=None: [r[key] for r in runs if key in r and (rep is None or r["run"] == rep)]
    out = {"url": args.url, "tickers": args.tickers, "repeats": args.repeats,
           "measured_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "browser": "headless Chromium (Playwright)", "machine": machine_info(), "runs": runs,
           "summary": {"first_load_s": summ(ok("first_load_s")),
                       "first_load_of_first_run_s": ok("first_load_s")[:1],
                       "screen_run1_s": summ(ok("screen_s", 1)), "screen_run2_s": summ(ok("screen_s", 2)),
                       "build_run1_s": summ(ok("build_s", 1)), "build_run2_s": summ(ok("build_s", 2)),
                       "screen_all_s": summ(ok("screen_s")), "build_all_s": summ(ok("build_s")),
                       "errors": [r for r in runs if "error" in r], "warnings": [r for r in runs if "warning" in r]}}
    save_json(Path(args.out), out)
    print(f"saved {args.out}")


# ------------------------------------------------------------------------------------------- report

def f(v, nd=2):
    return "-" if v is None else f"{v:.{nd}f}"


def row_of(label, s, nd=2):
    if nd == 2 and s and s.get("n") and s.get("p50", 1) < 0.1:
        nd = 3
    if not s or not s.get("n"):
        return f"| {label} | 0 | - | - | - | - |"
    return f"| {label} | {s['n']} | {f(s['p50'], nd)} | {f(s['p95'], nd)} | {f(s['max'], nd)} | {f(s['min'], nd)} |"


def ms_row(label, s):
    if not s or not s.get("n"):
        return f"| {label} | 0 | - | - | - |"
    return f"| {label} | {s['n']} | {s['p50'] * 1e3:.2f} | {s['p95'] * 1e3:.2f} | {s['max'] * 1e3:.2f} |"


HDR = "| Measure | n | p50 (s) | p95 (s) | max (s) | min (s) |\n|---|---:|---:|---:|---:|---:|"
HDR_MS = "| Measure | n | p50 (ms) | p95 (ms) | max (ms) |\n|---|---:|---:|---:|---:|"


def render_md(d: dict, browser: dict | None, live: dict | None) -> str:
    m, L = d.get("meta", {}), []
    w, sw, b, c, rs, su = (d.get(k) for k in ("warm", "switch", "build", "cold", "resolve", "startup"))
    L += ["# Runtime of the peer screen", "",
          "Measured with `scripts/measure_runtime.py` (same tool for the live site, see the last section). "
          "Raw timings: `runtime.json`.", "", "## Method", ""]
    L += [f"- Machine: {m.get('cpu')}, {m.get('cores')} cores, {m.get('ram_gb')} GB RAM, {m.get('platform')}.",
          f"- Python {m.get('python')}; packages: " + ", ".join(f"{k} {v}" for k, v in (m.get('packages') or {}).items() if v) + ".",
          f"- Last measured (UTC): {m.get('measured_at_utc')}.",
          "- Sample: the 32 companies of `benchmark/reference_peers.yaml`, 10 peers, region Global, default size band "
          "(the settings the app builds by default). One screen = one `select_peers` call.",
          "- Percentiles: p50 and p95 by linear interpolation over all screens of the table (n shown). With n = 5 the p95 "
          "is almost the maximum; read it as 'about the worst case', not as a stable estimate.",
          "- Warm: market-data cache filled (24h SQLite cache, entries written between 13 Dec 20:07 UTC and now). The real cache is "
          "never modified: the warm and build phases work on a consistent copy (sqlite backup), the cold phase on an empty "
          "temporary file. A screen counts as fully warm only if it made no Yahoo download and no cache write.",
          "- Stages, measured by wrapping `build_target`, `build_pool` and `_screen_many` in the measuring process "
          "(no source edit): target lookup (one market-data call for the target), stage 1 (region/size pre-filter and "
          "candidate pool, no market data), stage 2a (market-data screening of the pool, up to 150 lookups, 6 threads), "
          "stage 2b (dedupe, scoring, ranking).", ""]
    if su:
        L += ["## 1. Process start-up (once per process, reported separately)", "",
              "| Step | Seconds |", "|---|---:|",
              f"| import `comps.pipeline` (pandas, yfinance, ...) | {f(su['import_pipeline_s'])} |",
              f"| load equity universe ({su['universe_companies']:,} companies, parquet) | {f(su['load_universe_s'])} |",
              f"| load description vectors (npz) | {f(su['load_descriptions_s'])} |",
              f"| build name index ({su['name_index_size']:,} entries) | {f(su['build_name_index_s'])} |",
              f"| **loading + index total** | **{f(su['total_startup_s'])}** |", "",
              (f"Spread over {len(su['repeat_fresh_processes']['total_startup_s'])} fresh processes (first row = the table above): total "
               + ", ".join(f"{x:.2f}" for x in su['repeat_fresh_processes']['total_startup_s']) + " s; name index "
               + ", ".join(f"{x:.2f}" for x in su['repeat_fresh_processes']['build_name_index_s']) + " s. " if su.get('repeat_fresh_processes') else "")
              + f"{su['note']} On the hosted app these three run once per server process (`st.cache_resource`), so the "
              "first visitor after a restart pays them, later visitors do not.", ""]
    if w:
        fw, al = w["summary_fully_warm"], w["summary_all_screens"]
        L += ["## 2. Warm screen (`select_peers`, cache warm)", "",
              f"{w['config']['passes']} passes x {w['config']['companies']} companies = {w['n_screens']} screens "
              f"({w['n_errors']} errors). Fully warm (no Yahoo call): {w['n_fully_warm']}; screens that still made "
              f"live Yahoo downloads (a candidate not in the cache): {w['n_with_live_calls']}.", "",
              "Fully warm screens (headline):", "", HDR,
              row_of("total per screen", fw["total_s"]), row_of("target lookup", fw["target_s"]),
              row_of("stage 1: pre-filter + pool (no market data)", fw["stage1_s"]),
              row_of("stage 2a: screening, cache reads", fw["screen_fetch_s"]),
              row_of("stage 2b: scoring + ranking", fw["scoring_s"]), "",
              "All screens, including those that made live calls:", "", HDR,
              row_of("total per screen", al["total_s"]), "", "By pass (fully warm, total):", "", HDR]
        for p, s in w["summary_by_pass"].items():
            L.append(row_of(f"pass {p}", s))
        L += ["", "Slowest screens:", ""] + [f"- {r['ticker']} (pass {r['pass']}): {r['total_s']:.2f} s, Yahoo downloads {r['yahoo_downloads']}"
                                              for r in w["slowest"]] + [""]
    if c:
        L += ["## 3. Cold screen (empty cache, live Yahoo Finance calls)", ""]
        if c.get("partial"):
            L += [f"**PARTIAL: {c['partial']}**", ""]
        L += [f"Companies: {', '.join(c['config']['companies_requested'])} (requested); pause {c['config']['pause_between_s']} s "
              f"between companies; {c['config']['cache']}.", "", HDR,
              row_of("total per screen, cold", c["total"]), row_of("of which: market-data screening (stage 2a)", c["screen_fetch"]),
              row_of("same company again, same process (cache now filled)", c["second_run_same_process"]), "",
              "| Company | total (s) | target (s) | stage 1 (s) | stage 2a fetch (s) | stage 2b (s) | pool | Yahoo downloads | errors | 2nd run (s) |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in c["screens"]:
            if "total_s" in r:
                L.append(f"| {r['ticker']} | {r['total_s']:.1f} | {r['target_s']:.1f} | {r['stage1_s']:.2f} | {r['screen_fetch_s']:.1f} | "
                         f"{r['scoring_s']:.2f} | {r['pool_size']} | {r['yahoo_downloads']} | {r['failed_lookups']} | "
                         f"{f(r.get('same_company_second_run_s'))} |")
            else:
                L.append(f"| {r['ticker']} | error: {r.get('error')} | | | | | | | | |")
        if c["total"].get("n") and w:
            ratio = c["total"]["p50"] / max(w["summary_fully_warm"]["total_s"]["p50"], 1e-9)
            L += ["", f"Cold versus warm in plain words: a screen with an empty cache has a median of {c['total']['p50']:.1f} s "
                  f"against {w['summary_fully_warm']['total_s']['p50']:.2f} s warm, about {ratio:,.0f} times as long. Almost all of "
                  "the cold time is waiting for Yahoo Finance (stage 2a); the pool building and the scoring cost the same in both cases. "
                  "Warm-cache speed is the speed a visitor sees only for companies someone already screened in the last 24 hours "
                  "(and, on the hosted app, only while that server's cache file survives; Community Cloud restarts empty)."]
        L.append("")
    if b:
        L += ["## 4. Full build (`run_comps`: screen + financials + FX + multiples), cache warm", ""]
        if b.get("partial"):
            L += [f"**PARTIAL: {b['partial']}**", ""]
        p0 = b["prime_pass_0"]
        L += [f"Pass 0 primes the cache copy for peers whose full financials had never been downloaded: "
              f"{p0['builds_needing_live_calls']} of the {b['config']['companies']} builds needed live calls "
              f"({p0['yahoo_downloads']} Yahoo downloads); its median was {f((p0['total'] or {}).get('p50'))} s "
              f"(max {f((p0['total'] or {}).get('max'))} s). It is not part of the warm figures. "
              f"Then {b['config']['passes_warm']} warm passes:", "", HDR,
              row_of("run_comps, fully cached", b["warm_fully_cached"]),
              row_of("run_comps, all warm-pass builds", b["warm_all_incl_live_calls"]), ""]
        if b["n_build_errors"]:
            L += [f"{b['n_build_errors']} warm-pass builds raised an error and are excluded.", ""]
        L += ["Slowest warm builds: " + ", ".join(f"{r['ticker']} {r['total_s']:.2f} s" for r in b["slowest_warm"]), ""]
    if sw:
        L += ["## 5. Switching peer set and comparability line (no screening, no network)", "",
              f"{sw['reps_per_company']} repetitions per company over the finished warm screens; "
              f"{sw['companies_with_alternatives']} of 32 companies have at least one alternative set.", "", HDR_MS,
              ms_row("`peer_set_options`: auto option + `build_alternatives` (once per screen)", sw["build_alternatives_incl_auto_option"]),
              ms_row("switch to one alternative (`choose_peer_set`, alternatives already built)", sw["switch_to_alternative_choose_peer_set"]),
              ms_row("`assess_screen` comparability line for a peer set", sw["assess_screen_comparability_line"]), ""]
    if rs:
        st = rs["search_py_state"]
        L += ["## 6. Name lookup (`NameIndex.resolve`)", "",
              f"Measured last, in its own process, on `{st['file']}` as it was on disk at that moment: sha256 prefix "
              f"`{st['sha256']}`, modified {st['mtime_utc']}, {st['bytes']:,} bytes. (Another agent was editing this file; a "
              "later edit can change these numbers, re-run the `resolve` phase.) "
              f"{rs['queries']} typical queries x {rs['reps_per_query']} calls; index build in this process: "
              f"{rs['name_index_build_s_this_process']:.2f} s.", "", HDR_MS,
              ms_row("resolve, all calls", rs["all_calls"]), ms_row("resolve, first call per query", rs["first_call_per_query"]), "",
              "| Query | first call (ms) | median (ms) | outcome |", "|---|---:|---:|---|"]
        L += [f"| {r['query']} | {r['first_call_s'] * 1e3:.2f} | {r['median_s'] * 1e3:.2f} | {r['outcome']} |" for r in rs["per_query"]]
        L.append("")
    if browser:
        s = browser["summary"]
        L += ["## 7. Browser, local server (headless Chromium)", "",
              f"URL {browser['url']}, tickers {', '.join(browser['tickers'])}, {browser['repeats']} runs each, a fresh page "
              "(fresh Streamlit session) per run. 'Screen' = Enter pressed until the heading '1 · Peers for ...' is visible; "
              "'Build' = click on Build comps until '2 · Comps for' is visible; 'First load' = navigation until the heading "
              "'Global Trading Comps' is visible. Run 1 of a ticker may include live Yahoo calls, run 2 shows the server-side cached time.", "",
              HDR, row_of("first load (every page)", s["first_load_s"]), row_of("screen, run 1", s["screen_run1_s"]),
              row_of("screen, run 2 (server cache warm)", s["screen_run2_s"]), row_of("build, run 1", s["build_run1_s"]),
              row_of("build, run 2", s["build_run2_s"]), "", "| Ticker | run | first load | screen | build | heading |",
              "|---|---:|---:|---:|---:|---|"]
        L += [f"| {r['ticker']} | {r['run']} | {f(r.get('first_load_s'))} | {f(r.get('screen_s'))} | {f(r.get('build_s'))} | "
              f"{r.get('heading', r.get('error', ''))} |" for r in browser["runs"]]
        L.append("")
    L += ["## Live site" if live else "## Live site (to be filled after deploy)", ""]
    if live:
        s = live["summary"]
        L += [f"URL {live['url']}, measured {live['measured_at_utc']}, tickers {', '.join(live['tickers'])}.", "", HDR,
              row_of("first load", s["first_load_s"]), row_of("screen, run 1", s["screen_run1_s"]),
              row_of("screen, run 2", s["screen_run2_s"]), row_of("build, run 1", s["build_run1_s"]),
              row_of("build, run 2", s["build_run2_s"]), ""]
    else:
        L += ["Not measured yet. Run, from the repo root and with the venv active:", "", "```",
              "export PLAYWRIGHT_BROWSERS_PATH=\"$PWD/.venv/ms-playwright\"",
              "python scripts/measure_runtime.py live --url <PUBLIC_URL> --tickers ULVR.L AAPL RACE.MI SAP.DE NESN.SW 7203.T \\",
              "    --out benchmark/results/step4/live.json",
              "python scripts/measure_runtime.py report --json benchmark/results/step4/runtime.json \\",
              "    --md benchmark/results/step4/runtime.md --browser-json /path/to/local_browser.json \\",
              "    --live-json benchmark/results/step4/live.json", "```", "",
              "(The tool handles the Community Cloud iframe and clicks 'Yes, get this app back up' if the app sleeps; the "
              "wake-up time is part of the first load and is flagged `woke_sleeping_app` in the JSON.)", ""]
    L += ["## Caveats", "",
          "- Single machine (the Apple M1 above), single network path; no repetition across days.",
          "- Yahoo Finance latency varies by time of day and by rate-limiting: cold numbers are indicative, n is small by design "
          "(few companies, paused, to stay clear of rate limits).",
          "- The hosted app has less CPU than this machine and a fresh, empty market-data cache after every restart, so expect "
          "the live first screens to look like the cold table, and local warm numbers to be optimistic there.",
          "- Warm numbers are in-process; in the app every user action also pays Streamlit's rerun and rendering cost, shown in "
          "the browser section.",
          "- Start-up was measured with the data files in the OS page cache.", ""]
    return "\n".join(L)


def cmd_report(args) -> None:
    d = load_json(Path(args.json))
    browser = load_json(Path(args.browser_json)) if args.browser_json else d.get("browser_local")
    live = load_json(Path(args.live_json)) if args.live_json else d.get("live_site")
    if args.browser_json:
        d["browser_local"] = browser
    if args.live_json:
        d["live_site"] = live
    save_json(Path(args.json), d)
    Path(args.md).parent.mkdir(parents=True, exist_ok=True)
    Path(args.md).write_text(render_md(d, browser, live))
    print(f"wrote {args.md}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    lo = sub.add_parser("local", help="engine timings")
    lo.add_argument("--phases", default="startup,warm,switch,build")
    lo.add_argument("--json", default=str(DEFAULT_JSON))
    lo.add_argument("--scratch", default=str(DEFAULT_SCRATCH))
    lo.add_argument("--cache", default=str(ROOT / "cache" / "comps_cache.sqlite"), help="cache to copy for warm phases")
    lo.add_argument("--startup-repeats", type=int, default=3, help="fresh processes for the start-up spread")
    lo.add_argument("--passes", type=int, default=3)
    lo.add_argument("--reps", type=int, default=5, help="repetitions per item for switch / resolve")
    lo.add_argument("--cold-tickers", nargs="+", default=["ULVR.L", "AAPL", "RACE.MI", "SAP.DE", "7203.T"])
    lo.add_argument("--pause", type=float, default=60.0, help="seconds between cold companies")
    lv = sub.add_parser("live", help="browser timings against a running app")
    lv.add_argument("--url", required=True)
    lv.add_argument("--tickers", nargs="+", required=True)
    lv.add_argument("--out", required=True)
    lv.add_argument("--repeats", type=int, default=2, help="runs per ticker (2 = second run shows server-cached time)")
    lv.add_argument("--timeout", type=int, default=420, help="seconds per wait")
    lv.add_argument("--pause", type=float, default=2.0, help="seconds between runs")
    rp = sub.add_parser("report", help="render runtime.md")
    rp.add_argument("--json", default=str(DEFAULT_JSON))
    rp.add_argument("--md", default=str(DEFAULT_MD))
    rp.add_argument("--browser-json")
    rp.add_argument("--live-json")
    args = ap.parse_args()
    {"local": cmd_local, "live": cmd_live, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    main()
