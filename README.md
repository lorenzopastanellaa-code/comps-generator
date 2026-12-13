# Global Trading Comps Generator

Enter any listed ticker (AAPL, RACE.MI, NESN.SW, 7203.T, …). The tool finds comparable public
companies, pulls their financials, builds Enterprise Value step by step, computes trading multiples,
and exports an Excel comps table in investment-banking format.

> Status: **Phase 5** done: data layer, peer selection, multiples, live-formula Excel export,
> Streamlit web app and command line.

## Features
- Global peer screening by industry/sector, size band and region, ranked by a transparent similarity score
- EV build-up: Market Cap + Debt + Preferred + Minority Interest − Cash
- EV/Revenue, EV/EBITDA, EV/EBIT, P/E, LTM and NTM, with "NM" handling and outlier flags
- FX conversion of every figure to one reporting currency at a single date
- Excel export with live formulas, blue inputs / black formulas, summary stats and implied valuation range
- Streamlit UI and a command-line interface

## Setup (macOS)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Quick start
**Web app** (opens http://localhost:8501 in your browser; Ctrl+C in the terminal to stop):
```bash
source .venv/bin/activate
streamlit run app.py
```
1. Sidebar: ticker, peer region, size band, number of peers, then **Find peers**.
2. Review the ranked candidates (score breakdown and rationale for each). Untick to remove a peer;
   type tickers in *Add peers manually* to add your own.
3. Pick the reporting currency and lease treatment, then **Build comps**: multiples with summary stats,
   EV build-up, implied valuation and data flags, plus **Download Excel**.

**Command line** (same engine, same Excel file):
```bash
python cli.py RACE.MI                                       # 10 peers, USD, saves ./output/...xlsx
python cli.py RACE.MI --peers 8 --region Europe --band 0.2 5 --currency EUR
python cli.py RACE.MI --include RMS.PA MC.PA --exclude STLAM.MI --exclude-leases
python cli.py NESN.SW --peers-only                          # just the ranked candidates
python cli.py --help
```

## Module-level tools
Check the normalized data for any tickers (values in native currency and USD):
```bash
python -m comps.data.fetch AAPL RACE.MI 7203.T            # add --currency EUR, --refresh
```
Find and rank peers (shows the funnel and the score breakdown):
```bash
python -m comps.peers.select RACE.MI --top 15
python -m comps.peers.select MSFT --band 0.1 10 --region "North America"
python -m comps.peers.select RACE.MI --include RMS.PA CFR.SW --exclude F
```
Step-by-step EV build-up and multiples for a company:
```bash
python -m comps.calc.multiples RACE.MI 7203.T            # add --currency EUR, --exclude-leases
```
Build the Excel comps table (saved in ./output/, git-ignored) and open it:
```bash
python -m comps.output.excel RACE.MI                       # 10 auto-selected peers
python -m comps.output.excel RACE.MI --peers 7 --include RMS.PA MC.PA CFR.SW KER.PA MONC.MI BC.MI 1913.HK \
    --out output/RACE.MI_comps_luxury.xlsx                 # your own peer set
open output/RACE.MI_comps_*.xlsx                           # macOS: opens in Excel
```
The workbook: **Comps** (formulas), **Inputs** (blue hardcodes in original currency), **Peer Selection**.
Change any blue cell and everything recalculates.

## Tests
```bash
source .venv/bin/activate
pytest            # offline unit tests (synthetic data, no network)
pytest -m live    # live checks against Yahoo Finance
pytest --cov=comps --cov-report=term-missing   # coverage
```

## Project structure
```
comps-generator/
├── comps/
│   ├── data/models.py       # CompanyData: the provider-independent record
│   ├── data/fetch.py        # fetch & normalize company data for one ticker
│   ├── data/cache.py        # SQLite cache (24h for company data, permanent for past FX)
│   ├── data/fx.py           # FX conversion to the reporting currency
│   ├── peers/universe.py    # global universe: one primary listing per company, filters
│   ├── peers/select.py      # funnel + transparent 0-100 similarity score
│   ├── calc/multiples.py    # EV build-up, multiples, NM, outliers, stats, implied valuation
│   ├── output/excel.py      # bank-formatted Excel export with live formulas
│   ├── ui/view.py           # display tables shared by the app and the CLI
│   └── pipeline.py          # ticker -> peers -> data -> FX -> comps (shared by Excel/CLI/UI)
├── app.py                   # Streamlit UI (config in .streamlit/config.toml: localhost only)
├── cli.py                   # command line
├── tests/
├── output/                  # generated Excel files (git-ignored)
├── cache/                   # local data cache (git-ignored)
├── SPEC.md                  # project spec
└── DECISIONS.md             # finance / methodology decision log
```

## Methodology
See [DECISIONS.md](DECISIONS.md).

## Known limitations
- **Data source:** yfinance is an unofficial Yahoo Finance wrapper. Data can be incomplete, delayed,
  or rate-limited. The data layer is isolated behind one module so it can be swapped for a paid
  provider (FactSet, Capital IQ, Bloomberg, Refinitiv) without touching the calculations or the output.
- **LTM for semi-annual reporters** (many European companies) falls back to the last fiscal year, since yfinance has no half-year statements. Flagged as stale.
- **No NTM EBITDA/EBIT consensus** in yfinance: NTM EV/EBITDA and EV/EBIT will be NM.
- **Basic shares**, not fully diluted (no option/RSU data for the treasury stock method).
- **Reported, not adjusted** EBIT/EBITDA (one-offs not normalised).
- **Captive finance debt** (e.g. Toyota Financial Services) is included in total debt and flagged.
- **Peer classification is standardized** (GICS-style): it can't tell luxury from mass-market cars.
  Use manual include/exclude for judgment calls.
- **Multi-class share structures** can make provider market caps wrong (e.g. Lindt); flagged, not fixed.
- **financedatabase is a static snapshot**: stale tickers and renamed companies are cleaned up by the
  live market-data check, but recent IPOs may be missing.
