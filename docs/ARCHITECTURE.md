# Architecture

This page explains how the code is organised and how data flows from a ticker to a comps table, an
Excel file and a verdict on the peers. For what the numbers mean, see the Methodology section of the
[README](../README.md); every design choice has an entry in [DECISIONS.md](../DECISIONS.md).

## Layers

One engine, three front ends. `app.py` (Streamlit), `cli.py` and the Excel module all call the same
functions in `comps/pipeline.py`, so a number cannot differ between them.

| Layer | Module | Does |
|---|---|---|
| Data | `comps/data/fetch.py`, `fx.py`, `cache.py`, `models.py` | Downloads from the provider (yfinance), normalises into `CompanyData`, caches 24 hours. LTM, NTM, balance sheet and the data-quality flags are built here. Nothing downstream sees the provider. |
| Peers | `comps/peers/universe.py`, `search.py`, `embeddings.py`, `select.py`, `ownership.py`, `alternatives.py` | The listed universe, name lookup, business-description vectors, the two-stage screen, the rules for companies that are not independent, and the alternative peer sets. |
| Calculation | `comps/calc/multiples.py`, `comparability.py`, `target_price.py` | EV bridge, multiples, statistics, implied valuation; the ok / caution / poor verdict; the peer-implied price (a weighted blend of the implied valuation). |
| Output | `comps/output/excel.py`, `comps/ui/view.py`, `comps/ui/tokens.py`, `theme.py`, `charts.py` | The workbook; the display tables shared by app and CLI; the app's look and its charts. |
| Orchestration | `comps/pipeline.py`, `comps/refresh.py` | select, fetch, FX, comps, verdict; and the daily watchlist refresh. |

## Data flow: from a name to a verdict

```
name or ticker ──► NameIndex (in memory, no network) ──► ticker
                                                           │
                    select_peers  (one screen, ≤150 market-data calls)
                    pool → size band → score → ranked candidates  (PeerSelection)
                                                           │
            ┌──────────────────────────────────────────────┤  no further market-data calls
            ▼                                              ▼
   auto_option(selection, n)               build_alternatives(selection, n)
   the automatic top n                     "industry" and "profile", only if usable
            └───────────────┬──────────────────────────────┘
                            ▼  the user picks one set, edits it, presses Build comps
        build_from_tickers: fetch each company ► one FX date ► convert ► multiples ► statistics
                            ▼
                         CompsRun ──► comparability  (assess_comps) ──► banner / CLI block / Excel line
                            ▼
                    workbook_bytes (Excel)
```

## Peer-set switching: screen once

The expensive step is the screen: up to 150 market-data calls. The alternative peer sets do not repeat it.

1. `select_peers` scores every candidate that passes the size band and returns a `PeerSelection` that holds the
   whole scored table (`selection.candidates`).
2. `pipeline.peer_set_options(selection, n)` returns the automatic list and the alternatives. Each alternative
   in `comps/peers/alternatives.py` is a different sort and filter of that same table (same industry and
   nearest market cap; or closest EBITDA margin and growth). It reads columns that are already there, so it
   makes no market-data call, and it is only offered when it has enough peers and differs enough from the
   automatic list.
3. The app computes the alternatives once per screen (`run_selection` in `app.py`) and keeps them in the
   session. Switching calls `pipeline.choose_peer_set` and only changes which rows are ticked, so it is
   instant (about a millisecond, see `benchmark/results/step4/runtime.md`).
4. The one exception is the hand-picked (curated) set. It comes from a different screen, so switching to or from
   it screens again.
5. The CLI does the same with `--peer-set`: one screen, then `choose_peer_set`. `--peers-only` lists the sets
   available for the company.

A run records which set it used (`CompsRun.peer_set`). If the user edits the list by hand, the run is
labelled as a custom list, so a rule is never credited with peers it did not choose.

## Comparability verdict

- **Computed in** `comps/calc/comparability.py`. `assess_comps(result)` takes a finished `CompsResult` and
  returns a `ComparabilityCheck` (level ok, caution or poor, with its reasons). `CompsRun.comparability` in
  `pipeline.py` calls it and adds the names of the other peer sets available.
- **A lighter version on screening data.** `assess_screen`, called from `comps/ui/view.py`, uses only the
  margin and growth gaps of the screened candidates. It produces the one-line note under the peer-set
  switch, before any comps are built.
- **Shown in three places, from the same object:** the banner above the figures in `app.py`, the
  `COMPARABILITY` block printed by `cli.py`, and the verdict line on the Comps and Implied Valuation
  sheets in `comps/output/excel.py` (assessed at export through `CompsRun.export_options`). The Excel file
  also keeps its own live formula for the implied-price gap (D-046), which uses the same threshold.
- **Thresholds** live in `ComparabilityConfig`; the rules are in README (Comparability check) and D-058.
- **Two structural findings** sit next to the numeric ones: `ownership` (a peer that is not an independent
  company, D-065) and `peer_mix` (a set that mixes kinds of business, D-068). They can raise ok to caution,
  never to poor. The screen passes the links it found and the user overrode (`PeerSelection.related`).

## Peer-implied price

- **Computed in** `comps/calc/target_price.py`. `target_price(result, weights=None)` reads the implied share
  prices already on `CompsResult.implied` (one per multiple, at the peers' 25th percentile, median and 75th
  percentile) and returns a `TargetPrice`: the weighted low / mid / high, the lines used with their weights,
  and the lines left out with the reason. It never recomputes a multiple or a bridge.
- **One rule for what enters the blend** (`candidates`): not NM, at least 3 peers, positive prices; P/E only
  for a bank or insurer; no EV multiples for a target that is itself a holding structure.
- **Shown in three places, from the same object:** the card above the football field in `app.py` (weights as
  number inputs that always add up to 100%, in a fragment so only that part of the page redraws), the
  `TARGET PRICE` block of `cli.py` (`--weights`), and a block on the Implied Valuation sheet where the
  weights are blue input cells and the blended price is a live `SUMPRODUCT`.
- **Not the same as** the implied-price line of the comparability check (D-046), which is an unfiltered
  median kept as an alarm. The interface calls that one a cross-check (D-067).

## The app's look

`comps/ui/tokens.py` holds the design tokens: an ink and slate scale, ONE accent colour, green and red
for discount and premium, amber for "shown but left out", an 8px spacing grid, two radii and one motion
curve (220ms ease-out). `comps/ui/theme.py` turns them into the CSS for the sidebar, cards, controls and
tables and into small functions that return HTML (`header`, `steps`, `how_it_works`, `banner`, `kpi_row`,
`target_card`, `preview_card`, `skeleton`, `bank_table_html`). `comps/ui/charts.py` builds the three Plotly
figures (valuation scatter, multiples strip, football field) from a `CompsResult`; it holds no finance
logic. `app.py` calls `theme.inject_theme()` once per run. Streamlit's own solid colours are set in the
`[theme]` section of `.streamlit/config.toml`; a test (`tests/test_theme.py`) checks that they match the
tokens. The icon, favicon and wordmark are in `assets/`. The chart uses short CSS transitions for peer-set changes and respects reduced motion.
The landing comparison in `comps/ui/desk.py` reads recorded, converted inputs from `assets/ferrari.json`.
Both sets use the production calculations, chart and workbook builder. The Unilever summary remains
an optional example. A failed request can offer an archived workbook after checking its sheets, target
and market date. The browser receives a web app manifest and high-resolution shortcut icons from
Streamlit static serving. No service worker caches financial data.

## Deploys: new files under a running server

The hosting service updates the app by pulling new files into a server that keeps running. The script is
read again from disk, but modules imported earlier would stay in memory in their old version. So `app.py`
starts every run by asking `comps/freshness.py` whether the project's Python files changed since the
process last looked; if they did, the loaded modules and the shared caches are dropped and re-imported,
and a browser session started on older code is reset (a link rebuilds its view from the query string).
If an import still fails because an old module is in memory, the app reloads once and runs again
(DECISIONS D-064).

## Tests and measurement

- `tests/` holds the offline suite (synthetic or recorded data, no network) and a few live tests.
- `tests/test_regression_benchmark.py` replays recorded inputs for the 32 benchmark companies and pins the
  automatic top 10, the alternative sets and the verdicts. The recorded inputs are in
  `tests/fixtures/regression/`; `scripts/build_regression_fixtures.py` rebuilds them on purpose.
- `scripts/measure_runtime.py` times the screen, the build, a peer-set switch and the verdict; its output is in
  `benchmark/results/step4/runtime.md`. The before and after peer-selection results are in
  `benchmark/results/step4/report.md`.

## Automated daily refresh

Every weekday at **18:30 UTC** (after the European close), a GitHub Actions workflow
([`daily-refresh.yml`](../.github/workflows/daily-refresh.yml)) rebuilds the comps for every company in
[`watchlist.yaml`](../watchlist.yaml) and commits the Excel files to the repo:

```
snapshots/
├── 2026-12-14/            one folder per run day: RACE.MI_comps.xlsx, AAPL_comps.xlsx, … + manifest.json
├── 2026-12-15/
└── latest/                the most recent good file for each company + manifest.json
```

- **Watchlist:** edit `watchlist.yaml` to change the tickers. Peers, currency, retention and retry
  delay are set there too.
- **One ticker failing doesn't stop the run.** Each ticker runs `python cli.py TICKER --refresh` in its
  own process.
  - A transient failure is logged and retried once after the configured delay, then the
    run moves on.
  - If it still fails, `latest/` keeps the previous good file, marked as stale in the manifest.
  - The job only fails if *no* ticker could be refreshed.
- **Retention:** dated folders older than 30 days are deleted on each run, so the working tree stays
  small. Git history keeps old versions; each file is about 25 KB.
- **In the app:** the sidebar's *Daily comps* section shows the time of the latest refresh, with a
  download button per company.
- **Run it by hand:** on GitHub, open **Actions → daily-refresh → Run workflow**. Locally:
  `python -m comps.refresh`.

## Keeping the live app awake

Streamlit Community Cloud puts a free app to sleep when nobody has visited it for a while, and the
next visitor then sees a "This app has gone to sleep" screen. A second workflow
([`keep-awake.yml`](../.github/workflows/keep-awake.yml)) prevents that:

- Every 4 hours it opens the live app in headless Chromium (Playwright), using
  [`scripts/keep_awake.py`](../scripts/keep_awake.py). A plain HTTP ping is not enough, because only a
  real browser session counts as a visit.
- If the sleep screen is showing, it presses **"Yes, get this app back up!"**, then waits for the
  *Global Trading Comps* heading.
- If the app has not loaded within 3 minutes the job fails, and GitHub's failure email is the alert.
  A screenshot is kept for 7 days only in that case.
- Run it by hand: **Actions → keep-awake → Run workflow**, or locally
  `python scripts/keep_awake.py` (needs `pip install playwright && playwright install chromium`).

---

# Considered and not pursued: a separate API and site (Phase 9B plan)

> **Status: not pursued (2026-12-14).** We stay on Streamlit Community Cloud: free, and a single deploy
> instead of an API plus a separate site. Kept as a record of the option that was considered.

## Goal
A fast, always-on backend for a custom front end (Phase 9C), without touching the valuation engine.
The Streamlit app keeps running until the new site is live.

```
                 ┌──────────────── GitHub Actions (weekdays 18:30 UTC) ────────────────┐
                 │ python -m comps.refresh → snapshots/latest/*.xlsx  (today)          │
                 │                          → snapshots/latest/*.json  (new: same run) │
                 └───────────────┬─────────────────────────────────────────────────────┘
                                 │ commit
                                 ▼
 Browser ──► Next.js site (9C) ──┤  landing page + default demo: static JSON from the repo,
                                 │  bundled at build time → no backend call, loads instantly
                                 │
                                 └─► FastAPI service (api/) on Fly.io ──► comps/ engine (unchanged)
                                        live tickers, peer edits, Excel        └─► Yahoo Finance (cached)
```

## API (`api/`, FastAPI)
| Endpoint | Does | Engine call |
|---|---|---|
| `GET /peers?ticker=&n=&region=&band_lo=&band_hi=&set=` | Ranked candidates with every score component ("why this peer") | `select_peers` |
| `POST /comps` body: `{ticker, peers?, n, currency, include_leases, set, include, exclude}` | Multiples, statistics, EV build-up, implied valuation, sanity check, footnotes | `run_comps` / `build_from_tickers` |
| `GET /comps/{ticker}/excel?…same params…` | The bank-formatted workbook (same file as the app's download) | `workbook_bytes` in `comps/output/excel.py` |
| `GET /demo` | The precomputed default demo (read from `snapshots/latest/*.json`, no Yahoo call) | none |
| `GET /health` | Liveness + data dates | none |

- **Schemas:** the engine's dataclasses (`CompanyData`, `ScreeningData`, `FxInfo`, `CompsResult` parts) are exposed
  through Pydantic `TypeAdapter`s, so there is no second copy of the models and `comps/` stays unchanged. Thin
  response models in `api/schemas.py` only flatten what JSON cannot carry (DataFrames → rows). The peer score is
  returned as a generic list of `{component, points, max, detail}`, so the peer-selection redesign (in progress)
  can add components without breaking the contract.
- **Caching (as today, plus one layer):** disk cache for raw Yahoo data (24 h) and the universe (30 days) on a
  persistent volume; a small in-memory cache of finished results keyed by request parameters (15 min).
  The universe parquet is built in CI and shipped in the image, so the server never downloads 97k listings.
- **Errors:** Yahoo rate limits become `503` with "data provider busy, retry in a minute" (never a partial
  table); unknown tickers `404`; bad parameters `422` (Pydantic).
- **Protection:** CORS limited to the site's domain(s) and localhost; a per-IP rate limit (e.g. 20 comps/min) so
  one visitor cannot exhaust the Yahoo quota for everyone.
- **Tests:** every endpoint with FastAPI's `TestClient` and the existing offline fake providers (no network),
  plus contract tests that the JSON matches the engine's numbers and the Excel bytes equal `workbook_bytes` output.

## Hosting choice: Fly.io, always-on small machine (~USD 4/month)
| Option | Cold start | Cost for one always-on 512 MB instance | Verdict |
|---|---|---|---|
| Render Free | Spins down after 15 min idle; ~1 min to wake | 0 | Same problem as Streamlit: rejected |
| Render Starter | none | ~USD 7/month | Works, most expensive |
| Railway Hobby | none if "Serverless" sleep is off | USD 5/month subscription incl. USD 5 usage; 512 MB always-on uses most of it | Works; usage-based bill can drift |
| **Fly.io** | none with `min_machines_running = 1`, `auto_stop_machines = "off"` | shared-cpu-1x 512 MB ≈ USD 3.69/month + 1 GB volume ≈ USD 0.15 | **Chosen:** cheapest always-on, Docker, EU region next to the main markets |

Measured: a comps run peaks at ~190 MB of memory, so 512 MB is enough (the universe rebuild needs more, and
stays in CI). Region `fra` (Frankfurt). Deploys from GitHub Actions with `flyctl deploy` after tests pass.
Prices change: check fly.io/pricing when creating the account.

## Static snapshots
`comps.refresh` already runs every weekday for the watchlist. It will also write one JSON per ticker (the same
payload as `POST /comps`) plus `snapshots/latest/index.json`. The front end imports these at build time, and the
site host rebuilds on every push, so the landing page and demo always show the last refresh without a backend call.

## Risks
- **Yahoo from cloud IPs:** shared data-centre IPs are rate-limited more often. Mitigations: persistent cache,
  the snapshot path for the demo, the per-IP limit, a clear `503`. A paid data provider can replace Yahoo behind
  the existing `DataProvider` interface (D-001) if needed.
- **Future embeddings (peer redesign):** the API will load only precomputed vectors (NumPy, a few tens of MB),
  never a language model, to stay within 512 MB.

## Out of scope here
Front-end design (9C), branding (9D). The Streamlit app is retired only after the new site is live.
