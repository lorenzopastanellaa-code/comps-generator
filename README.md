# Global Trading Comps Generator

Enter any listed ticker (AAPL, RACE.MI, NESN.SW, 7203.T, …). The tool finds comparable public
companies, pulls their financials, builds Enterprise Value step by step, computes trading multiples,
and exports an Excel comps table in investment-banking format.

> Status: **Phase 0** (project skeleton). No business logic yet.

## Features (planned)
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

## Usage
_Coming in later phases._
```bash
python cli.py <TICKER>        # command line
streamlit run app.py          # web UI
```

## Tests
```bash
source .venv/bin/activate
pytest
```

## Project structure
```
comps-generator/
├── comps/
│   ├── data/fetch.py        # fetch & normalize company data for one ticker
│   ├── data/fx.py           # FX conversion to the reporting currency
│   ├── peers/universe.py    # load & filter the global equity universe
│   ├── peers/select.py      # score and rank peer candidates
│   ├── calc/multiples.py    # EV build-up, multiples, NM handling, summary stats
│   └── output/excel.py      # bank-formatted Excel export
├── app.py                   # Streamlit UI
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
- _More to be documented as phases are built._
