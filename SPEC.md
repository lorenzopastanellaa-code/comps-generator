# Design Specification: Global Trading Comps Generator

This document defines what the tool does and the rules it must follow. Methodology choices made while
implementing it, with their rationale, are logged in [DECISIONS.md](DECISIONS.md). Usage and results
are in the [README](README.md).

## 1. Goal

A user enters the ticker of any listed company on any exchange worldwide (e.g. `AAPL`, `RACE.MI`,
`NESN.SW`, `7203.T`). The tool:

1. identifies comparable public companies,
2. retrieves and normalizes their market and financial data,
3. computes valuation multiples on a consistent basis, and
4. exports a comparable-companies table in the format used by investment banks.

### Scope
- **In scope:** trading comparables (public-market multiples) for listed operating companies, LTM and
  NTM, in a single reporting currency.
- **Out of scope:** precedent transactions, DCF, sector-specific multiples (e.g. P/B for banks, EV/EBITDAR,
  EV/reserves), and adjusted (non-GAAP) earnings.

## 2. Architecture

Modular: each module has one responsibility and is testable on its own. Modules live in the `comps/`
package. A package named `output/` would collide with the `./output/` folder for generated files, and a
top-level `data` package would clash with common library names.

| Module | Responsibility |
|---|---|
| `comps/data/models.py` | `CompanyData`: the provider-independent record passed between layers |
| `comps/data/fetch.py` | Fetch and normalize data for one ticker (provider adapter) |
| `comps/data/fx.py` | Convert all figures to a user-chosen reporting currency (default USD) |
| `comps/data/cache.py` | Local cache so repeated runs don't re-download data |
| `comps/peers/universe.py` | Load and filter the global equity universe |
| `comps/peers/select.py` | Score and rank peer candidates |
| `comps/calc/multiples.py` | EV build-up, multiples, NM handling, summary statistics, implied valuation |
| `comps/output/excel.py` | Bank-formatted Excel export (files saved in `./output/`) |
| `comps/pipeline.py` | Orchestration shared by every front end: select → fetch → FX → comps |
| `app.py` / `cli.py` | Streamlit web interface / command-line interface |
| `tests/` | Offline unit and integration tests; live tests marked separately |

**Tech stack:** Python 3.12+, pandas, yfinance (market and financial data), financedatabase (global
equity universe with sector / industry / country classification), openpyxl (Excel), Streamlit (UI),
pytest.

### Data layer
- The data provider sits behind an interface (`fetch`, `screen`). The calculation, output and UI
  layers depend only on `CompanyData`, so a commercial provider (FactSet, Capital IQ, Bloomberg,
  Refinitiv) can replace yfinance by adding one adapter.
- yfinance is an unofficial API and can be incomplete, delayed or rate-limited. Data gaps must be
  flagged, never silently filled with numbers.
- A local cache (SQLite / parquet) avoids repeated downloads and reduces rate-limit exposure.

## 3. Finance rules

**Enterprise Value.** Built from its components and never taken from the provider's precomputed EV:

```
Enterprise Value = Market Cap + Total Debt + Preferred Equity + Minority Interest − Cash & Equivalents
```

Each component is shown separately.

**Multiples.** EV/Revenue, EV/EBITDA, EV/EBIT and P/E, each LTM and NTM (forward) where data exists.
EV multiples pair EV with pre-financing metrics. P/E pairs equity value with net income to common
shareholders.

**Not meaningful values.**
- A negative, zero or missing denominator gives **"NM"**, never a number.
- Extreme values above a configurable cap (e.g. EV/EBITDA > 100x) are flagged as outliers.

**Currency.**
- All figures are converted to one reporting currency using FX rates as of a single date.
- The original currency and the FX rate used are shown for every company.

**Dating.** The data date (price date) and fiscal year end are recorded for each company.

**Summary statistics.**
- Max, 75th percentile, Mean, Median, 25th percentile and Min across the peer set.
- NM values (and flagged outliers) are excluded.
- The number of companies in each statistic is shown.

**Implied valuation.**
- The target's implied value comes from applying the peers' 25th percentile, median and 75th
  percentile multiples to the target's metric.
- Implied EV is bridged to equity value and per-share price.

## 4. Peer selection

- **Classification:** same industry first. If too few candidates remain, widen to industry group, then
  sector.
- **Size:** market cap within a band around the target (default 0.25x–4x, configurable), compared in a
  common currency.
- **Region filter (optional):** Global, Europe, North America, Asia, or same country as the target.
- **Ranking:** a transparent similarity score from industry match, size proximity, revenue growth
  similarity and margin similarity. Each candidate's score breakdown is shown, so the user can see
  why it was picked.
- **Uniqueness:** one listing per company (cross-listings and depositary receipts de-duplicated).
- **Manual control:** the user can add and remove peers. Manually added peers are scored and labelled.

## 5. Excel output (investment-banking conventions)

- **Live formulas:** multiples, summary statistics and the implied valuation are live Excel formulas,
  not hardcoded values. Changing an input updates every dependent figure.
- **Colour code:** blue font for hardcoded inputs, black for formulas.
- **Number formats:** amounts in millions to 1 decimal; multiples as `0.0x`; not-meaningful values shown
  as "NM".
- **Header:** target name, data date and reporting currency.
- **Footnotes:** data sources, definitions, and per-company data flags.
- **Layout:** the target company appears separately below the peer set, with the implied valuation
  range from the 25th–75th percentile multiples.

## 6. Interfaces

- **Web app (Streamlit):**
  - ticker input; filters for region, size band and number of peers;
  - editable peer list with score breakdown;
  - preview of the comps table, EV build-up and implied valuation;
  - Excel download.
- **Command line:** the same options, printed preview, Excel file saved to `./output/`.
- Every interface uses the same pipeline, so the figures shown and exported are always identical.

## 7. Quality requirements

- Every calculation has unit tests, including edge cases: negative EBITDA, missing debt, mixed
  currencies, minor currency units.
- The exported workbook is verified by recalculating it and comparing every multiple and statistic
  with the Python results.
- Offline tests use synthetic data and need no network. Tests against the live data provider are
  marked and run separately.
- Every methodology choice is recorded with its rationale in [DECISIONS.md](DECISIONS.md).
