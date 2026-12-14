# Global Trading Comps Generator

[![tests](https://github.com/lorenzopastanellaa-code/comps-generator/actions/workflows/tests.yml/badge.svg)](https://github.com/lorenzopastanellaa-code/comps-generator/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)

Enter a company name or any listed ticker in the world (`ferrari`, `LVMH`, `AAPL`, `RACE.MI`, `7203.T`). The tool finds comparable
public companies, pulls their financials, builds Enterprise Value step by step, converts everything to
one currency at one date, computes trading multiples and exports a **bank-formatted Excel comps table
with live formulas**.

Web app (Streamlit) · command line · Excel output · 390+ tests, with every exported workbook
recalculated in tests and checked against the Python engine.

![Comps table](docs/screenshots/comps-table.png)

---

## What it does

| Step | What happens | You see |
|---|---|---|
| **1. Screen peers** | Start from a company name or ticker. A wide candidate pool: companies whose business description is closest to the target's, the same industry, and neighbours of the closest matches, in the target's sector and adjacent sectors. Size band 0.1x–10x of the target's market cap (lower edge never above $50bn), optional region filter. | Ranked candidates with a 0–100 business-model-first score and the reason for each pick |
| **2. Edit the list** | Untick peers, add your own tickers (scored the same way, marked "manually added"), or choose a hand-picked set where one exists | The peer set you'd defend in a meeting |
| **3. Build comps** | Fetch financials → LTM/NTM → FX at one date → EV bridge → multiples → statistics → implied valuation | Multiples, EV build-up, implied share price range, data flags |
| **4. Export** | One-click Excel download | Formatted workbook: blue inputs, black formulas, live statistics |

![Peer selection](docs/screenshots/peer-selection.png)

<!-- Excel screenshot: save one as docs/screenshots/excel.png, then remove this comment's arrows.
![Excel output](docs/screenshots/excel.png)
-->

## Example: Ferrari (RACE.MI), data as of 11 Dec 2026

Standard classifications put Ferrari with automakers, because there is no "luxury cars" industry.
Ferrari sells about 14,000 cars a year on waiting lists, with luxury-goods margins. The automatic screen
looks at business descriptions and margins, not only the label, and a hand-picked **luxury peer set**
(`peers_overrides.yaml`, with the rationale written down) is one click away as an explicit choice.
The sets give very different answers, which is why peer selection is the key judgment in comps
(figures below are from the earlier, classification-first screen and will be refreshed):

| Peer set | Ferrari | Peer 25th pct | Peer median | Peer 75th pct | Peers in stats | Implied price (25th–75th) | Share price |
|---|---|---|---|---|---|---|---|
| **EV / LTM EBITDA** | | | | | | | |
| Luxury, curated (Hermès, LVMH, Richemont, Kering, Moncler, Cucinelli; Porsche shown but excluded †) | 23.2x | 8.4x | 12.0x | 15.8x | 6 | €132 – €255 | €380 |
| Automakers, auto-selected (GM, Toyota, Ford, Mercedes, Hyundai, Honda, Kia, Eicher, …) | 23.2x | 9.4x | 17.6x | 25.9x | 2 | €149 – €424 | €380 |
| **P / E NTM** | | | | | | | |
| Luxury, curated | 34.4x | 18.2x | 21.7x | 26.4x | 7 | €201 – €293 | €380 |
| Automakers, auto-selected | 34.4x | 6.4x | 7.5x | 9.9x | 10 | €70 – €110 | €380 |

How to read it:
- **Luxury median of 12.0x looks low for luxury, and it is correct.** The sector de-rated sharply in
  2026 (LVMH is down about 38% over 52 weeks). LVMH at 8.4x and Kering at 8.3x match second sources
  (Morningstar 8.9x for LVMH on S&P's EBITDA). The set is split: Hermès, Richemont and Cucinelli at
  15.6–16.8x, the diversified and turnaround names at 8–8.4x.
- **Six of the ten automakers have captive finance arms** (GM Financial, Ford Credit, Toyota Financial
  Services, …). Their consolidated EV includes a lending book, so their EV multiples are shown with
  "†" but left out of the statistics (DECISIONS D-047). That is why only 2 automakers count for
  EV/EBITDA. P/E is unaffected and gives the cleaner automaker read: 7.5x against Ferrari's 34.4x.
- On the automaker set the median implied price is 75% below the market price, so the app and the
  Excel file show a **"peer set may not be comparable" warning** (threshold 50%, editable). On the
  luxury set the gap is 45%: Ferrari still trades at a premium, but within a range the peers can frame.

A comps table frames Ferrari's premium; it does not explain it away.

The app opens on Unilever (`ULVR.L`), where the automatic screen does well on the benchmark (precision@10 0.80, recall@10 0.47). Ferrari is a one-click example, **"Case study: Ferrari — auto vs luxury peers"**, which opens `RACE.MI` with the peer-set toggle (Auto-selected | Luxury peers (curated)) in view.

![Implied valuation](docs/screenshots/implied-valuation.png)

Command-line output for the same run (trimmed):

```text
$ python cli.py RACE.MI --currency EUR
TRADING MULTIPLES  (* = above outlier cap, † = captive finance; both excluded from statistics)
Ticker            Company                          Mkt cap (EURm)  EV (EURm)  EV / LTM EBITDA  P / E NTM
P911.DE           Dr. Ing. h.c. F. Porsche AG (a)        40,903.9   45,552.9            6.7x†      26.7x
CFR.SW            Compagnie Financière Richemont SA     107,599.7  104,833.7            16.8x      21.7x
RMS.PA            Hermès International                  128,661.7  118,637.7            15.6x      26.2x
...
Median                                                                                  12.0x      21.7x
RACE.MI (target)  Ferrari N.V.                           66,564.7   67,955.9            23.2x      34.4x
Premium / (discount) to median                                                          93.6%      58.7%
  (a) Dr. Ing. h.c. F. Porsche AG: captive finance (Porsche Financial Services): EV includes the
      finance arm's debt, so EV multiples are overstated (†); excluded from the statistics.
```

## Methodology

Every choice is logged with its reasoning in [DECISIONS.md](DECISIONS.md) (58 entries). The key ones:

**Enterprise Value**, built from components, never the provider's EV:

```
EV = Market cap + Total debt (incl. lease liabilities) + Preferred equity + Minority interest − Cash & short-term investments
```
- Market cap = price × shares across **all** share classes (Alphabet and BYD would be understated otherwise).
- Balance sheet = latest **complete** period. Debt and cash always come from the same date.
- Leases are in debt by default, so IFRS and US GAAP lessees are comparable. One switch excludes them.

**Financials**
- **LTM** = sum of the last four reported quarters (checked to be consecutive). Otherwise the last fiscal year, flagged.
- **EBIT** = reported operating income. **EBITDA** = EBIT + D&A from the cash-flow statement.
- **Net income** = attributable to common shareholders. **P/E** uses equity value, not EV.
- **NTM** = time-weighted blend of current and next fiscal-year consensus (e.g. 5% FY26E + 95% FY27E in December).

**Currency**
- Every figure is converted to one reporting currency at **one valuation date**.
- Price, financials and estimates each keep their own currency and rate (Tencent trades in HKD but reports in CNY).
- Minor units are normalised (GBp → GBP ÷ 100).
- The original currency and FX rate are shown next to every company.

**Multiples & statistics**
- EV/Revenue, EV/EBITDA, EV/EBIT and P/E, LTM and NTM.
- Negative or missing denominator → **NM**, never a number.
- Outliers above a cap (e.g. EV/EBITDA > 50x) are shown with `*` and excluded from the statistics. The caps are editable in Excel.
- Max / 75th percentile / Mean / Median / 25th percentile / Min, matching Excel `PERCENTILE.INC`.
- **Implied valuation:** the peer 25th percentile, median and 75th percentile multiples × the target's metric → implied EV → less net debt and other claims → implied price per share in the trading currency.

**Daily snapshots.** Each snapshot is a complete, independent comps run on that day:
- that day's prices and FX rates, and the latest filings and consensus available;
- peers re-screened from scratch.

Comparing two snapshots therefore shows market moves *and* any change in the peer set. The Peer
Selection sheet in each file records which peers were used and why.

**Peer selection: business model first.** Industry labels can mislead (Ferrari is filed under
"Automobiles"), so candidates are found in two stages:

1. **Candidate pool** (no market-data calls): the 100 companies whose *business description* is
   closest to the target's (sentence-embedding similarity, model `BAAI/bge-small-en-v1.5`, vectors
   rebuilt weekly), the closest 40 in the same industry and 20 in the same industry group, and the
   closest neighbours of the target's 10 nearest matches ("peer-of-peer"). The description search
   covers the target's sector plus adjacent sectors (e.g. Consumer Discretionary ↔ Consumer Staples).
2. **Screen and score** (one market-data call per candidate, at most 150): live market cap within
   0.1x–10x (the lower edge is never above $50bn, so the largest companies still get a peer pool), then a 0–100 score, shown for every candidate:

| Component | Points |
|---|---|
| Business similarity | 42 (1 = as close as the target's nearest description, 0 = median company in its sector) |
| Classification match | 11 (same industry 100% · industry group 60% · sector 30% · adjacent sector 0) |
| EBITDA margin similarity | 21 (0 at a 20-percentage-point gap) |
| Size closeness | 21 (log scale: 2x bigger and 2x smaller score the same; 0 at the band edge) |
| Revenue growth similarity | 5 (0 at a 20-percentage-point gap) |

Missing data scores 0, so a company is never rewarded for gaps. The weights were tuned on a benchmark
of 32 companies whose own filings name their peers (`benchmark/`), and checked on 9 companies held out
of the tuning (DECISIONS D-049, D-051, D-052, D-053 to D-055). No ticker-specific rule is used.

**Data hygiene at screening.**
- **One listing per company** (39,842 companies). Depositary receipts and cross-listings on third-country venues are dropped by general venue rules: the home listing or the primary US listing is kept. Share classes of the same company collapse into one row. Preferred-share lines are dropped (D-053).
- **Market-cap check.** The provider's market cap is reconciled against price × shares. If other share classes explain the gap, the all-class figure is kept and flagged. If the gap is 2x or more and nothing explains it, the company is excluded from scoring, with a visible flag (D-054).
- **Size floor for mega caps.** The lower edge of the size band is never above $50bn. The funnel shows a "size floor applied" note (D-055).

## Excel output (IB conventions)

- **Comps:** header block (target, data date, currency, units), merged column groups (Market Data | Financials | EV/Revenue | EV/EBITDA | EV/EBIT | P/E), peers, Max / 75th / Mean / Median / 25th / Min, and the target below in light blue. Gridlines off, frozen panes, landscape print fitted to one page wide, a colour legend and footnotes.
- **Implied Valuation:** target share price at the peer 25th percentile / median / 75th percentile multiples, plus a football-field chart with the current share price as a vertical line. The equity bridge uses named cells (`=(EV-NetDebt)/SharesOut/FX`), and a live banner warns when the median implied price is more than 50% (editable) from the market price.
- **Company Data:** every hardcoded number in blue, in the company's *original* currency, so any figure can be checked against the annual report; then the FX conversion and EV build-up as formulas.
- **Notes:** sources, definitions, FX rates used and data dates. **Peer Selection:** the screening funnel and score breakdown.
- **Colour means something:** blue = input, black = formula; target multiples green below / red above the peer median (conditional formatting, so it updates live); growth and margins green / red; amber + `*` = outlier and amber + `†` = captive finance, both excluded from the statistics; `‡` = curated peer; grey italic = NM. The web app uses the same palette.
- **Levers:** a lease switch, outlier caps, a per-company captive-finance switch and the sanity threshold on the Company Data sheet. Change one and every multiple, statistic, implied price and the chart update.
- **Clean by default:** columns that are NM for every company are hidden (with a note), helper columns are grouped and hidden, and every column is wide enough for its widest value, KRW and IDR included (tested, no `####`).
- **Formatting:** millions to 1 decimal, multiples `0.0x`, "NM", footnotes with sources, definitions and per-company data flags.

## Validation

**Final run on five regions** (10 peers, USD; data as of 11–13 Dec 2026):

| Target | Region | Peers found | EV/EBITDA target vs peer median | Implied price, EV/EBITDA 25th–75th | Price | Workbook check |
|---|---|---|---|---|---|---|
| AAPL Apple | North America | 5 (only 5 companies within 0.25x–4x of a ~$5tn company) | 28.8x vs 15.5x | $172 – $236 | $338.65 | 0 errors, 0 mismatches |
| RACE.MI Ferrari | Europe | 10, same industry | 23.2x vs 10.7x | €116 – €207 | €380.25 | 0 errors, 0 mismatches |
| 7203.T Toyota | Japan | 10, widened to sector (3 automakers in the band) | 10.7x vs 15.9x | ¥2,739 – ¥6,828 | ¥3,365 | 0 errors, 0 mismatches |
| 0700.HK Tencent | Greater China | 10, widened to sector | 8.8x vs 7.9x | HK$278 – HK$436 | HK$347.20 | 0 errors, 0 mismatches |
| BHP.AX BHP | Australia | 10, same industry | 6.4x vs 8.0x | A$55.67 – A$97.16 | A$56.10 | 0 errors, 0 mismatches |

The table above predates the curated peer sets and the captive-finance exclusion (Phase 9A), which change the Ferrari and Toyota numbers, and the business-model-first screen with its wider size band and size floor, which changes every peer set (Apple now has 10 peers); see the Ferrari example and `benchmark/results/step2_after/` for current figures.

"Workbook check": the exported file is recalculated with an independent Excel engine and every EV,
multiple and statistic must equal the Python calculation (690 cells, tolerance 1e-9).

**Automated tests**
- 393 offline tests: synthetic data, no network, about 12 seconds. 88% coverage.
- They cover the EV bridge, NM and outlier rules, FX (including cross rates and minor units), LTM/NTM construction, peer scoring, name search (accents, legal suffixes, typos, ambiguity, ticker passthrough), universe listing rules, market-cap reconciliation, the size floor, the Excel formulas (recalculated and tied to Python, including "change an input → stats update"), the CLI, and the Streamlit app driven headlessly.
- 8 live tests against Yahoo Finance, including the five-region run above.
- CI runs the offline suite on Python 3.12 and 3.13 on every push.
- The daily refresh is tested offline too: retry, carry-on after a failure, stale-file fallback, 30-day pruning and the workflow definition.

## Run it

```bash
git clone https://github.com/lorenzopastanellaa-code/comps-generator.git
cd comps-generator
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt        # runtime + test dependencies

streamlit run app.py                       # web app on http://localhost:8501
pytest                                     # offline tests
pytest -m live                             # live tests (network)
```

**Command line** (same engine, same Excel file):
```bash
python cli.py RACE.MI                                       # 10 peers, USD, saves ./output/...xlsx
python cli.py ferrari --peers-only                          # a name works too; it prints what it resolved to
python cli.py "louis vuitton" --peers-only                  # resolves to LVMH (MC.PA)
python cli.py RACE.MI --peers 8 --region Europe --band 0.2 5 --currency EUR
python cli.py RACE.MI --peer-set curated                    # the hand-picked luxury set instead of the automatic screen
python cli.py 7203.T --include 7267.T --exclude F --exclude-leases
python cli.py NESN.SW --peers-only                          # only the ranked candidates
```
Name search ignores case, accents and legal suffixes, and tolerates small typos. If one company clearly matches, the CLI uses it and prints it. If several plausible companies match (`python cli.py porsche` finds Porsche AG and Porsche SE), it prints the matches and exits with code 3. It never guesses silently.

**Shareable links:** the app's URL always reproduces the current view, e.g.
`?ticker=RACE.MI&peers=8&region=Europe&ccy=EUR&build=1` (add `&set=curated` for the hand-picked peer set where one exists). Links always carry the resolved ticker, even if you typed a name.

<details>
<summary>Module-level tools (for debugging the data)</summary>

```bash
python -m comps.data.fetch AAPL RACE.MI 7203.T       # normalized data, native currency and USD
python -m comps.peers.select RACE.MI --top 15        # funnel + score breakdown
python -m comps.calc.multiples RACE.MI               # step-by-step EV walkthrough
python -m comps.output.excel RACE.MI --peers 7 --include RMS.PA MC.PA
```
</details>

## Automated daily refresh

Every weekday at **18:30 UTC** (after the European close), a GitHub Actions workflow
([`daily-refresh.yml`](.github/workflows/daily-refresh.yml)) rebuilds the comps for every company in
[`watchlist.yaml`](watchlist.yaml) and commits the Excel files to the repo:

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
  - A failure (missing data, Yahoo rate limit) is logged and retried once after 60 seconds, then the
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
([`keep-awake.yml`](.github/workflows/keep-awake.yml)) prevents that:

- Every 4 hours it opens the live app in headless Chromium (Playwright), using
  [`scripts/keep_awake.py`](scripts/keep_awake.py). A plain HTTP ping is not enough, because only a
  real browser session counts as a visit.
- If the sleep screen is showing, it presses **"Yes, get this app back up!"**, then waits for the
  *Global Trading Comps* heading.
- If the app has not loaded within 3 minutes the job fails, and GitHub's failure email is the alert.
  A screenshot is kept for 7 days only in that case.
- Run it by hand: **Actions → keep-awake → Run workflow**, or locally
  `python scripts/keep_awake.py` (needs `pip install playwright && playwright install chromium`).

## Architecture

```
comps/
├── data/models.py      CompanyData: provider-independent record (the contract between layers)
├── data/fetch.py       yfinance adapter: download → normalize (LTM, NTM, balance sheet, flags)
├── data/fx.py          FX rates at one date; direct, inverse or cross via USD
├── data/cache.py       SQLite cache: 24h for company data, permanent for historical FX
├── peers/universe.py   ~40k-company global universe, one listing per company
├── peers/search.py     name/ticker lookup on the in-memory universe (no network)
├── peers/select.py     two-stage peer screen + transparent similarity score
├── peers/embeddings.py business-description vectors (built weekly, loaded at run time)
├── peers/benchmark.py  peer-selection benchmark against companies' own peer groups
├── peers/tune.py       score-weight tuning on the benchmark (tuning / hold-out split)
├── calc/multiples.py   EV bridge, multiples, NM/outliers, statistics, implied valuation
├── output/excel.py     bank-formatted workbook with live formulas
├── ui/view.py          display tables shared by the app and the CLI
├── pipeline.py         select → fetch → FX → comps (the single engine behind every front end)
└── refresh.py          daily watchlist refresh: retries, snapshots, latest/ copy, pruning
app.py                  Streamlit UI
cli.py                  command line
watchlist.yaml          tickers refreshed every weekday
snapshots/              daily Excel snapshots (written by GitHub Actions)
tests/                  offline unit/integration tests + live tests
```

The **data layer is swappable**: everything downstream only sees `CompanyData`. Moving to FactSet,
Capital IQ or Bloomberg means writing one adapter that implements `fetch()` and `screen()`. The
calculations, Excel output and UI stay unchanged.

## Known limitations

- **Data source.** yfinance is an unofficial Yahoo Finance wrapper. Data can be incomplete, delayed or rate-limited, especially from shared cloud servers. Some figures are wrong at the source (e.g. Lindt's market cap). These are flagged, not silently fixed.
- **Semi-annual reporters** (many European and Australian companies) fall back to the last fiscal year for LTM, because yfinance has no half-year statements. Flagged as stale.
- **No NTM EBITDA/EBIT consensus** in yfinance, so NTM EV/EBITDA and EV/EBIT are NM. NTM revenue and P/E are available.
- **Basic shares**, not fully diluted (no option or RSU data for the treasury stock method).
- **Reported, not adjusted** EBIT/EBITDA: one-offs are not normalised.
- **Captive finance** (Toyota, GM, Ford, BMW, Deere, …): yfinance has only consolidated balance sheets, so the industrial-only EV a banker would build is not possible. These companies are listed in `captive_finance.yaml`; their EV multiples are shown with † and excluded from the statistics, P/E still counts. The list is maintained by hand.
- **Peer selection is a judgment.** Business descriptions help where labels mislead, but they are short, generic text: Ferrari's description is still closest to other carmakers', and a conglomerate (Berkshire, Siemens) has no natural peer set. On the benchmark the screen finds about half of the competitors companies name themselves. Hand-picked sets (`peers_overrides.yaml`) and manual edits exist for these calls, always labelled.
- **Mega caps and the size floor.** The lower edge of the size band is never above $50bn, so the largest companies still get a peer pool (Microsoft: 56 candidates in the band instead of 6). The trade-off: a mega cap's peers are then much smaller companies. Apple's set includes Intel, AT&T, Cisco and Verizon. The funnel shows a "size floor applied" note.
- **Name suggestions appear on Enter**, not while you type. Press Enter or *Find peers* to see the matches.
- **Multi-class companies.** Market cap uses all share classes, but the unlisted classes are valued at the listed line's price.
- **financedatabase is a static snapshot.** Stale tickers are cleaned by the live market-data check, but very recent IPOs may be missing.

---

*MIT licensed. Educational project, not investment advice. Market data © its respective providers, retrieved via
yfinance. The workbooks in `snapshots/` and attached to releases contain figures derived from that data,
for illustration only.*
