# Runtime of the peer screen

Measured with `scripts/measure_runtime.py` (same tool for the live site, see the last section). Raw timings: `runtime.json`.

## Method

- Machine: Apple M1, 8 cores, 8.0 GB RAM, macOS-27.2.1-arm64-arm-64bit-Mach-O.
- Python 3.14.8; packages: pandas 3.1.2, numpy 2.5.5, yfinance 1.8.0, streamlit 1.68.0, playwright 1.66.0.
- Last measured (UTC): 2026-12-14T01:08:08+00:00.
- Sample: the 32 companies of `benchmark/reference_peers.yaml`, 10 peers, region Global, default size band (the settings the app builds by default). One screen = one `select_peers` call.
- Percentiles: p50 and p95 by linear interpolation over all screens of the table (n shown). With n = 5 the p95 is almost the maximum; read it as 'about the worst case', not as a stable estimate.
- Warm: market-data cache filled (24h SQLite cache, entries written between 13 Dec 20:07 UTC and now). The real cache is never modified: the warm and build phases work on a consistent copy (sqlite backup), the cold phase on an empty temporary file. A screen counts as fully warm only if it made no Yahoo download and no cache write.
- Stages, measured by wrapping `build_target`, `build_pool` and `_screen_many` in the measuring process (no source edit): target lookup (one market-data call for the target), stage 1 (region/size pre-filter and candidate pool, no market data), stage 2a (market-data screening of the pool, up to 150 lookups, 6 threads), stage 2b (dedupe, scoring, ranking).

## 1. Process start-up (once per process, reported separately)

| Step | Seconds |
|---|---:|
| import `comps.pipeline` (pandas, yfinance, ...) | 0.04 |
| load equity universe (39,842 companies, parquet) | 0.16 |
| load description vectors (npz) | 0.11 |
| build name index (39,842 entries) | 1.14 |
| **loading + index total** | **1.41** |

Spread over 3 fresh processes (first row = the table above): total 1.41, 1.23, 1.22 s; name index 1.14, 1.04, 1.06 s. Measured once in a fresh process; the parquet / npz files were in the OS page cache (read before). A truly cold disk read, or a re-download of the files, is slower. On the hosted app these three run once per server process (`st.cache_resource`), so the first visitor after a restart pays them, later visitors do not.

## 2. Warm screen (`select_peers`, cache warm)

3 passes x 32 companies = 96 screens (0 errors). Fully warm (no Yahoo call): 96; screens that still made live Yahoo downloads (a candidate not in the cache): 0.

Fully warm screens (headline):

| Measure | n | p50 (s) | p95 (s) | max (s) | min (s) |
|---|---:|---:|---:|---:|---:|
| total per screen | 96 | 0.28 | 0.50 | 0.80 | 0.22 |
| target lookup | 96 | 0.001 | 0.002 | 0.005 | 0.001 |
| stage 1: pre-filter + pool (no market data) | 96 | 0.22 | 0.37 | 0.70 | 0.17 |
| stage 2a: screening, cache reads | 96 | 0.048 | 0.072 | 0.099 | 0.031 |
| stage 2b: scoring + ranking | 96 | 0.014 | 0.027 | 0.059 | 0.007 |

All screens, including those that made live calls:

| Measure | n | p50 (s) | p95 (s) | max (s) | min (s) |
|---|---:|---:|---:|---:|---:|
| total per screen | 96 | 0.28 | 0.50 | 0.80 | 0.22 |

By pass (fully warm, total):

| Measure | n | p50 (s) | p95 (s) | max (s) | min (s) |
|---|---:|---:|---:|---:|---:|
| pass 1 | 32 | 0.26 | 0.35 | 0.51 | 0.22 |
| pass 2 | 32 | 0.28 | 0.48 | 0.67 | 0.23 |
| pass 3 | 32 | 0.32 | 0.50 | 0.80 | 0.25 |

Slowest screens:

- AAPL (pass 3): 0.80 s, Yahoo downloads 0
- 6723.T (pass 2): 0.67 s, Yahoo downloads 0
- NKE (pass 2): 0.59 s, Yahoo downloads 0
- UNP (pass 3): 0.51 s, Yahoo downloads 0
- BRK-B (pass 1): 0.51 s, Yahoo downloads 0

## 3. Cold screen (empty cache, live Yahoo Finance calls)

**PARTIAL: Yahoo rate limit after ULVR.L (1 of 5 companies measured); cold test stopped**

Companies: ULVR.L, AAPL, RACE.MI, SAP.DE, 7203.T (requested); pause 60.0 s between companies; empty temporary sqlite file, recreated for every company; market data AND FX both cold.

| Measure | n | p50 (s) | p95 (s) | max (s) | min (s) |
|---|---:|---:|---:|---:|---:|
| total per screen, cold | 0 | - | - | - | - |
| of which: market-data screening (stage 2a) | 0 | - | - | - | - |
| same company again, same process (cache now filled) | 0 | - | - | - | - |

| Company | total (s) | target (s) | stage 1 (s) | stage 2a fetch (s) | stage 2b (s) | pool | Yahoo downloads | errors | 2nd run (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ULVR.L | error: PeerSelectionError: ULVR.L: no market data available to size the peer search | | | | | | | | |

## 4. Full build (`run_comps`: screen + financials + FX + multiples), cache warm

Pass 0 primes the cache copy for peers whose full financials had never been downloaded: 0 of the 32 builds needed live calls (0 Yahoo downloads); its median was 0.49 s (max 0.73 s). It is not part of the warm figures. Then 3 warm passes:

| Measure | n | p50 (s) | p95 (s) | max (s) | min (s) |
|---|---:|---:|---:|---:|---:|
| run_comps, fully cached | 96 | 0.46 | 0.69 | 1.25 | 0.32 |
| run_comps, all warm-pass builds | 96 | 0.46 | 0.69 | 1.25 | 0.32 |

Slowest warm builds: V 1.25 s, 6723.T 0.80 s, SHEL.L 0.80 s, BHP.AX 0.71 s, JNJ 0.69 s

## 5. Switching peer set and comparability line (no screening, no network)

5 repetitions per company over the finished warm screens; 31 of 32 companies have at least one alternative set.

| Measure | n | p50 (ms) | p95 (ms) | max (ms) |
|---|---:|---:|---:|---:|
| `peer_set_options`: auto option + `build_alternatives` (once per screen) | 160 | 6.15 | 10.16 | 60.87 |
| switch to one alternative (`choose_peer_set`, alternatives already built) | 160 | 0.75 | 1.17 | 1.81 |
| `assess_screen` comparability line for a peer set | 430 | 0.37 | 0.94 | 1.62 |

## 6. Name lookup (`NameIndex.resolve`)

Measured last, in its own process, on `comps/peers/search.py` as it was on disk at that moment: sha256 prefix `95848b3880d8e8c7`, modified 2026-12-14T01:04:00+00:00, 33,127 bytes. (Another agent was editing this file; a later edit can change these numbers, re-run the `resolve` phase.) 20 typical queries x 5 calls; index build in this process: 1.01 s.

| Measure | n | p50 (ms) | p95 (ms) | max (ms) |
|---|---:|---:|---:|---:|
| resolve, all calls | 100 | 0.03 | 0.08 | 24.54 |
| resolve, first call per query | 20 | 0.05 | 1.39 | 24.54 |

| Query | first call (ms) | median (ms) | outcome |
|---|---:|---:|---|
| apple | 0.17 | 0.04 | resolved |
| AAPL | 0.04 | 0.02 | resolved |
| ferrari | 0.07 | 0.02 | resolved |
| porsche | 0.07 | 0.02 | ambiguous |
| unilever | 0.07 | 0.02 | resolved |
| ULVR.L | 0.03 | 0.02 | resolved |
| lvmh | 0.04 | 0.02 | resolved |
| nestle | 0.05 | 0.02 | resolved |
| samsung electronics | 0.08 | 0.03 | resolved |
| toyota | 0.06 | 0.03 | resolved |
| sap | 0.09 | 0.04 | resolved |
| shell | 0.05 | 0.03 | resolved |
| microsft | 24.54 | 0.04 | ambiguous |
| tesla | 0.04 | 0.02 | resolved |
| novo nordisk | 0.05 | 0.02 | resolved |
| hsbc | 0.04 | 0.02 | resolved |
| alibaba | 0.05 | 0.02 | resolved |
| volkswagen | 0.04 | 0.02 | resolved |
| coca cola | 0.08 | 0.04 | resolved |
| bnp paribas | 0.04 | 0.03 | resolved |

## 7. Browser, local server (headless Chromium)

URL http://localhost:8793, tickers ULVR.L, AAPL, RACE.MI, SAP.DE, NESN.SW, 7974.T, 2 runs each, a fresh page (fresh Streamlit session) per run. 'Screen' = Enter pressed until the heading '1 · Peers for ...' is visible; 'Build' = click on Build comps until '2 · Comps for' is visible; 'First load' = navigation until the heading 'Global Trading Comps' is visible. Run 1 of a ticker may include live Yahoo calls, run 2 shows the server-side cached time.

| Measure | n | p50 (s) | p95 (s) | max (s) | min (s) |
|---|---:|---:|---:|---:|---:|
| first load (every page) | 12 | 0.36 | 0.61 | 0.65 | 0.35 |
| screen, run 1 | 6 | 0.80 | 0.81 | 0.81 | 0.29 |
| screen, run 2 (server cache warm) | 6 | 0.30 | 0.80 | 0.80 | 0.29 |
| build, run 1 | 6 | 0.35 | 0.38 | 0.39 | 0.27 |
| build, run 2 | 6 | 0.33 | 0.35 | 0.35 | 0.24 |

| Ticker | run | first load | screen | build | heading |
|---|---:|---:|---:|---:|---|
| ULVR.L | 1 | 0.58 | 0.81 | 0.27 | 1 · Peers for Unilever PLC |
| AAPL | 1 | 0.35 | 0.80 | 0.34 | 1 · Peers for Apple Inc. |
| RACE.MI | 1 | 0.39 | 0.30 | 0.35 | 1 · Peers for Ferrari N.V. |
| SAP.DE | 1 | 0.35 | 0.79 | 0.34 | 1 · Peers for SAP SE |
| NESN.SW | 1 | 0.35 | 0.29 | 0.36 | 1 · Peers for Nestle S.A. |
| 7974.T | 1 | 0.65 | 0.81 | 0.39 | 1 · Peers for Nintendo Co., Ltd. |
| ULVR.L | 2 | 0.40 | 0.80 | 0.24 | 1 · Peers for Unilever PLC |
| AAPL | 2 | 0.36 | 0.30 | 0.34 | 1 · Peers for Apple Inc. |
| RACE.MI | 2 | 0.37 | 0.80 | 0.34 | 1 · Peers for Ferrari N.V. |
| SAP.DE | 2 | 0.35 | 0.31 | 0.33 | 1 · Peers for SAP SE |
| NESN.SW | 2 | 0.35 | 0.29 | 0.25 | 1 · Peers for Nestle S.A. |
| 7974.T | 2 | 0.37 | 0.30 | 0.35 | 1 · Peers for Nintendo Co., Ltd. |

## Live site (to be filled after deploy)

Not measured yet. Run, from the repo root and with the venv active:

```
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.venv/ms-playwright"
python scripts/measure_runtime.py live --url <PUBLIC_URL> --tickers ULVR.L AAPL RACE.MI SAP.DE NESN.SW 7203.T \
    --out benchmark/results/step4/live.json
python scripts/measure_runtime.py report --json benchmark/results/step4/runtime.json \
    --md benchmark/results/step4/runtime.md --browser-json /path/to/local_browser.json \
    --live-json benchmark/results/step4/live.json
```

(The tool handles the Community Cloud iframe and clicks 'Yes, get this app back up' if the app sleeps; the wake-up time is part of the first load and is flagged `woke_sleeping_app` in the JSON.)

## Caveats

- Single machine (the Apple M1 above), single network path; no repetition across days.
- Yahoo Finance latency varies by time of day and by rate-limiting: cold numbers are indicative, n is small by design (few companies, paused, to stay clear of rate limits).
- The hosted app has less CPU than this machine and a fresh, empty market-data cache after every restart, so expect the live first screens to look like the cold table, and local warm numbers to be optimistic there.
- Warm numbers are in-process; in the app every user action also pays Streamlit's rerun and rendering cost, shown in the browser section.
- Start-up was measured with the data files in the OS page cache.
