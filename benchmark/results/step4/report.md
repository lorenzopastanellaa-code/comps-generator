# Peer selection: before and after, in one place

This report collects the measured results of the peer-selection work (Steps 1 to 4). Every number
comes from a file in this folder tree; the source is named under each table. Market data: 14 Dec 2026,
one 24-hour cache for all runs, so before and after see the same prices and statements.

Benchmark: 32 companies (`benchmark/reference_peers.yaml`), 25 with a reference peer set taken from
the company's own filings (9 competitor lists, 16 pay peer groups). 23 companies were used to tune,
9 were held out and looked at once (`split` in the yaml file).

- **P@10** = share of our 10 peers that the reference names.
- **R@10** = share of the reference's reachable peers that we found.
- **Fit** = how far the target's multiple sits from the peer median, as a factor (1.00x = identical).

## 1. Hit rates against the reference sets

Before = classification-first screen (Step 1 baseline). After = two-stage, business-model-first
screen with the data-hygiene rules and the size floor (Step 2, DECISIONS D-051 to D-055).

| Group | n | P@10 before | P@10 after | R@10 before | R@10 after |
|---|---|---|---|---|---|
| All with a reference | 25 | 0.38 | 0.40 | 0.28 | 0.35 |
| Competitor lists | 9 | 0.39 | 0.48 | 0.45 | 0.60 |
| Pay peer groups | 16 | 0.37 | 0.35 | 0.19 | 0.21 |
| Tuning split | 16 | 0.39 | 0.41 | 0.31 | 0.36 |
| **Hold-out split** | 9 | 0.35 | 0.38 | 0.23 | 0.34 |

Source: `step1_baseline/summary.json`, `step2_after/summary.json`, `step2_after/comparison.md`
(per-company table there).

Reading: recall improved everywhere, most on competitor lists (the reference type that describes
business peers). Precision is roughly flat. The hold-out moved in the same direction as the tuning
split, so the weights were not fitted to noise. With 9 hold-out companies one company moves a mean
by about 0.1: differences of 0.03 are not evidence on their own.

## 2. Valuation fit of the automatic peer set

Median gap between the target's multiple and the peer median, and the share of companies more than
2x away.

| Multiple | Split | median gap before | after | off >2x before | after |
|---|---|---|---|---|---|
| EV/EBITDA LTM | all 32 | 1.23x | 1.32x | 15% | 14% |
| EV/Revenue LTM | all 32 | 1.38x | 1.44x | 22% | 22% |
| P/E NTM | all 32 | 1.38x | 1.36x | 25% | 16% |
| EV/EBITDA LTM | hold-out | 1.86x | 1.48x | 29% | 29% |
| EV/Revenue LTM | hold-out | 1.41x | 1.34x | 33% | 11% |
| P/E NTM | hold-out | 1.88x | 1.67x | 33% | 11% |

Source: `step2_after/comparison.md`.

Reading: the hold-out fit improved on all three multiples; on the full sample EV/EBITDA and
EV/Revenue medians are slightly wider and P/E is flat to better. The honest summary is "more of the
right companies, about the same valuation fit". The comparability check (next section) exists
because a ranked list cannot guarantee a good fit for every company.

## 3. Comparability check (Step 3, D-058)

How often each verdict is given, on the automatic peer set and on the set the company names itself
(the false-alarm test: a company's own list should rarely be called a poor fit).

| Peer set | Split | n | ok | caution | poor |
|---|---|---|---|---|---|
| Automatic | Tuning | 23 | 17 | 5 | 1 |
| Automatic | Hold-out | 9 | 4 | 3 | 2 |
| Company's own named peers | Tuning | 16 | 9 | 5 | 2 |
| Company's own named peers | Hold-out | 9 | 3 | 5 | 1 |

Source: `step3/comparability.md` (thresholds, grid and per-company table). Re-run after the
pre-merge fixes (financial companies judged on P/E only; implied value at or below zero): no verdict
changed in any of the 49 company and peer-set combinations.

Poor on the automatic set: Tesla (7.7x the peer median), Novo Nordisk, and Renesas (a reported
one-off gain inflates its margin; now flagged at the data level, D-062). 3 of 25 own-named sets are
poor, none of the 9 competitor lists.

## 4. Alternative peer sets (Step 3, D-059)

| Set | Tuning P@10 / R@10 | Hold-out P@10 / R@10 | Median margin gap (pts) | Median growth gap (pts) | Usable for |
|---|---|---|---|---|---|
| Automatic | 0.41 / 0.36 | 0.38 / 0.34 | 4.0 | 5.8 | 32 of 32 |
| Same industry, closest size | 0.35 / 0.31 | 0.25 / 0.20 | 8.2 | 8.1 | 28 of 32 |
| Similar margins and growth | 0.31 / 0.30 | 0.26 / 0.19 | 3.2 | 4.5 | 26 of 32 |

Source: `step3/alternatives.md`. At least one alternative is offered for 31 of 32 companies.

Reading: neither alternative beats the automatic list against the reference sets. They are offered
as different views (a classic industry cut; a financial-profile cut), labelled as such, never as a
silent replacement.

## 5. Size floor for the largest companies

D-055 keeps the lower size edge at $50bn at most, so a mega cap still has candidates. An adaptive
variant was built behind a switch (`PeerConfig.size_min_candidates`, off by default) and measured:
lower the edge from 0.1x of the target only until 20 candidates pass, never below $50bn. Gaps are
log(target multiple / peer median): 0 is a perfect fit, 0.69 a factor of two.

| Company | Policy | P@10 | R@10 | EV/EBITDA | EV/Revenue | P/E NTM | Margin gap (pts) |
|---|---|---|---|---|---|---|---|
| Apple | fixed $50bn | 0.50 | 0.36 | +0.87 | +0.69 | +0.63 | 3.8 |
| Apple | N = 20 | 0.60 | 0.43 | +0.53 | +0.40 | +0.53 | 5.6 |
| NVIDIA | fixed $50bn | 0.30 | 0.21 | -0.05 | +0.06 | -1.01 | 14.9 |
| NVIDIA | N = 20 | 0.40 | 0.29 | -0.05 | +0.25 | -0.82 | 16.9 |
| Microsoft | fixed $50bn | 0.90 | 0.69 | -0.05 | +0.40 | +0.16 | 20.5 |
| Microsoft | N = 20 | 0.80 | 0.62 | -0.08 | +0.40 | +0.05 | 25.5 |
| Tesla | fixed $50bn | n/a | n/a | +1.81 | +2.04 | +2.49 | 1.7 |
| Tesla | N = 20 | n/a | n/a | +2.13 | +1.94 | +2.28 | 4.1 |

Source: `size_floor_measured.md` (all 10 companies where the floor binds). The fixed-floor rows
reproduce `step2_after/results.json` exactly. For Visa, JPMorgan, Exxon, Johnson & Johnson and ASML
the top 10 changes by 0 to 2 names and the fit is unchanged.

Reading: Apple improves clearly; the three mega caps with a reference improve slightly on average
(P@10 0.57 to 0.60, R@10 0.42 to 0.44); Tesla's fit gets worse; the average EV/EBITDA gap over the
four companies whose set moves is flat (0.695 against 0.698) and the margin match worsens. Decision
(D-063): the fixed floor stays the default; the switch stays available.

## 6. Runtime

Local machine: Apple M1, 8 GB, Python 3.14. One screen = one `select_peers` call for 10 peers,
region Global. Source: `runtime.md` (method, per-stage tables), `runtime.json`.

| What | n | p50 | p95 |
|---|---|---|---|
| Process start-up, once (universe, vectors, name index) | 3 | 1.2 s | 1.4 s |
| Peer screen, market data cached | 96 | 0.28 s | 0.50 s |
| Full comps build, cached | 96 | 0.46 s | 0.69 s |
| Switch to another peer set | 160 | 0.75 ms | 1.2 ms |
| Comparability verdict | 430 | 0.37 ms | 0.94 ms |
| Name lookup | 100 | 0.03 ms | 0.08 ms |
| Browser, local: first page load | 12 | 0.36 s | 0.61 s |
| Browser, local: screen until the peer table shows | 12 | 0.30 to 0.80 s | 0.81 s |

Live site (hosted app, shared single CPU; headless browser from the same machine, 6 companies,
each twice; measured 14 Dec 2026 02:08 UTC on the redesigned version). Run 1 is the first time the
server sees the company after a restart, run 2 has its market data in the server's cache.

| What (live site) | n | p50 | p95 |
|---|---|---|---|
| First page load | 12 | 3.8 s | 6.6 s |
| Screen until the peer table shows, run 1 | 6 | 3.3 s | 4.2 s |
| Screen, run 2 | 6 | 1.8 s | 1.85 s |
| Build comps, run 1 | 6 | 3.9 s | 6.2 s |
| Build comps, run 2 | 6 | 1.35 s | 1.7 s |

With n = 6 the p95 is close to the slowest of the six. Source: `live.json`, `runtime.md`.

Not measured: a cold screen on this machine (empty cache, live provider calls). The provider
rate-limited the first cold company and the test was stopped; `runtime.md` section 3 is marked
partial. The live run 1 figures are the closest measured stand-in for a cold screen, but the hosted
cache was not confirmed empty for every company.

## 7. Tests that pin this behaviour

`tests/test_regression_benchmark.py` replays recorded inputs offline (no network) for the 32
benchmark companies: the automatic top 10, the alternative sets offered, the screening verdict, the
aggregate hit rates of section 1, and full comps for a subset. A change that moves any of them fails
the suite; the fixtures are rebuilt on purpose with `scripts/build_regression_fixtures.py`.

## Limits

- 32 companies, large and mega caps, 25 with a reference. Small and mid caps are not benchmarked.
- Reference sets are what companies say about themselves; pay peer groups mix size and talent
  competitors with business peers, which caps achievable precision.
- One market-data day. Fit numbers move with prices.
