# SPEC — Global Trading Comps Generator

> Source of truth for the project. Every phase must follow this spec.

I'm building a portfolio project for investment banking recruiting: a Global Trading Comps Generator.

## WORKSPACE RULES (strict)
- Work ONLY inside the current folder (comps-generator). Never read, modify, move or delete
  anything outside it.
- In the parent folder ("finance projects") there is an "Earnings Analyzer" app and an
  "earnings-analyzer" folder: never touch them, don't import from them, don't reference them.
- Initialize git inside comps-generator only (not in the parent folder).
- Use a local virtual environment in .venv (I'm on macOS, use python3). Never install packages globally.
- Add a .gitignore for .venv, caches, __pycache__, output files and .DS_Store.

## GOAL
User enters any listed company ticker (any exchange worldwide, e.g. AAPL, RACE.MI, NESN.SW, 7203.T).
The tool finds comparable public companies, pulls financial data, computes valuation multiples,
and exports a bank-quality Excel comps table.

## TECH STACK
- Python 3.11+, pandas, yfinance (market + financial data), financedatabase (global equity universe
  with sector/industry/country classification), openpyxl (Excel), streamlit (UI), pytest.
- Local cache (parquet or SQLite) so repeated runs don't re-download data and we avoid rate limits.

## ARCHITECTURE (modular, each module testable on its own)
- data/fetch.py      -> fetch & normalize company data for one ticker
- data/fx.py         -> FX conversion to a user-chosen reporting currency (default USD)
- peers/universe.py  -> load & filter the global equity universe
- peers/select.py    -> score and rank peer candidates
- calc/multiples.py  -> EV build-up, multiples, NM handling, summary stats
- output/excel.py    -> bank-formatted Excel export (files saved in ./output/)
- app.py             -> Streamlit UI;  cli.py -> command line
- tests/

## FINANCE RULES (must be correct, I will be asked about them in interviews)
- Enterprise Value = Market Cap + Total Debt + Preferred + Minority Interest - Cash & Equivalents.
  Show each component separately, don't just use a provider's precomputed EV.
- Multiples: EV/Revenue, EV/EBITDA, EV/EBIT, P/E — both LTM and NTM (forward) where data exists.
- Negative or missing denominators -> "NM", never a number. Flag extreme outliers (e.g. EV/EBITDA > 100x).
- All figures converted to one reporting currency using FX rates as of the same date; show the
  original currency and FX rate used.
- Record the data date and fiscal year end for each company.
- Summary rows: Max, 75th percentile, Mean, Median, 25th percentile, Min (excluding NM).

## PEER SELECTION LOGIC
- Same industry (primary), then same sector as fallback.
- Market cap within a size band (default 0.25x–4x of target, configurable).
- Optional region filter (Global / Europe / North America / Asia / same country).
- Rank by a transparent similarity score (industry match, size proximity, revenue growth, margin
  similarity). Show the score so the user understands why each peer was picked.
- User can add/remove peers manually.

## EXCEL OUTPUT (IB conventions)
- Live Excel formulas for multiples and summary stats (not hardcoded values).
- Blue font = hardcoded inputs, black = formulas.
- Numbers in millions, 1 decimal; multiples formatted as 0.0x; NM shown as "NM".
- Header with target name, date, currency; footnotes with sources and definitions.
- Target company shown separately below the peer set, with implied valuation range from
  25th–75th percentile multiples.

## WORKING STYLE
- We build in phases. Only do the phase I ask for, then stop.
- Explain finance decisions in plain language so I can defend them in an interview.
- Keep a DECISIONS.md file logging every finance/methodology choice and why.
- Write tests for every calc. Ask me if something is ambiguous.
- At the end of each phase: run the tests, tell me exactly which command to run in the
  VS Code terminal and what I should see, then make a git commit with a clear message.
- Known limitation to document: yfinance is unofficial and can be incomplete or rate-limited;
  the data layer must be swappable for a paid provider later.

## PHASE 0
Confirm you're in the comps-generator folder, create the .venv, project structure,
requirements.txt, .gitignore, README skeleton, SPEC.md, empty DECISIONS.md, init git,
first commit. Don't write business logic yet.

---

### Implementation note (layout)
The modules above live inside a `comps/` package (`comps/data/fetch.py`, `comps/output/excel.py`, …).
Reason: a Python package named `output/` would collide with the `./output/` folder where Excel files
are saved, and a top-level package named `data` clashes with common library names. Module
responsibilities are unchanged.
