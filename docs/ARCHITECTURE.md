# Architecture (Phase 9B plan) — NOT PURSUED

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
