# DECISIONS

Log of every finance / methodology choice and why. Newest at the bottom.

Format for each entry:

```
## D-XXX — <short title>   (Phase N, YYYY-MM-DD)
**Decision:** what we chose
**Why:** the reasoning, in plain language
**Alternatives considered:** what we rejected and why
**Interview line:** one or two sentences to defend it
```

---

## D-001 — Swappable data layer   (Phase 1, 2026-12-13)
**Decision:** Every provider returns the same `CompanyData` object (`comps/data/models.py`). yfinance is
one implementation (`YFinanceProvider`); its raw-to-clean mapping (`normalize_yfinance`) is a pure
function. FX sits behind its own `FxProvider` interface.
**Why:** yfinance is an unofficial Yahoo wrapper: free, but can be incomplete, wrong or rate-limited.
Isolating it means a FactSet / Capital IQ / Bloomberg feed can replace it without touching the
multiples or the Excel output.
**Interview line:** "The calc and output layers never see yfinance. They see a standard company
record, so swapping in a paid provider is one new class."

## D-002 — LTM = sum of the last four reported quarters   (Phase 1)
**Decision:** LTM revenue, EBIT, D&A and net income = sum of the 4 most recent quarters, which must be
consecutive (end dates 80–100 days apart). If not available (semi-annual reporters like Nestlé, data
gaps), fall back to the latest fiscal year and flag it. If one quarter is missing for a single line
item, that item is left blank (→ NM later), never a 3-quarter partial sum.
**Why:** LTM is the most recent full year of performance and puts companies with different fiscal
year ends (Apple Sep, Toyota Mar, Ferrari Dec) on the same time basis. The textbook formula
(last FY + YTD current − YTD prior) gives the same result as summing 4 quarters.
**Alternatives:** Always using the last fiscal year — simpler but can be up to 12 months stale and
mixes different periods across peers.
**Limitation:** yfinance does not provide half-year statements, so semi-annual reporters fall back to
the last fiscal year (flagged "stale" if more than 9 months old).
**Interview line:** "LTM = last annual + current YTD − prior YTD, equivalent to summing the last four
quarters. It aligns peers with different fiscal year ends."

## D-003 — Revenue = Gross profit + Cost of revenue when "Total Revenue" is missing   (Phase 1)
**Decision:** Revenue preference: provider "Total Revenue" → Gross Profit + Cost of Revenue →
"Operating Revenue".
**Why:** Yahoo's "Operating Revenue" line can leave out revenue streams. Ferrari FY2025: Operating
Revenue €6,825m vs reported net revenues €7,146m (= GP + COGS, which ties to the annual report).
**Interview line:** "I reconciled the provider's revenue to the annual report and found it dropped
revenue lines, so I rebuild it from gross profit plus cost of sales."

## D-004 — EBIT = reported operating income (not the provider's "EBIT")   (Phase 1)
**Decision:** EBIT = Operating Income as reported.
**Why:** Yahoo's "EBIT" row is pretax income + interest expense, so it includes non-operating items
(equity-method income, investment gains, FX). For Toyota that is ¥5.2tn vs ¥3.8tn operating income
in FY Mar-26. EV is the value of the operating business, so the denominator must be operating
profit.
**Limitation:** Not adjusted for one-offs (restructuring, impairments). A banker would normalise these
from the filings; we flag this as a known limitation.
**Interview line:** "EV belongs to all capital providers and reflects the core operations, so I pair it
with operating income, not a figure that includes non-operating gains."

## D-005 — EBITDA = EBIT + D&A from the cash-flow statement   (Phase 1)
**Decision:** We build EBITDA ourselves: operating income + depreciation & amortisation from the
cash-flow statement (fallback: income-statement "Reconciled Depreciation").
**Why:** D&A is often not a separate line on the income statement (it is embedded in COGS/SG&A), but
it is always added back in the cash-flow statement. The provider's own "Normalized EBITDA" is a
black box and differs from our build (e.g. Ferrari).
**Interview line:** "EBITDA isn't a GAAP line, so I build it transparently: operating income plus D&A
from the cash flow statement."

## D-006 — Net income = attributable to common shareholders   (Phase 1)
**Decision:** Use "Net Income Common Stockholders" (after minority interest and preferred dividends).
**Why:** P/E compares the market cap of common equity to the earnings that belong to common
shareholders. Using group net income including minorities would overstate earnings and understate P/E.
**Interview line:** "P/E is an equity multiple, so both numerator and denominator must belong only to
common shareholders."

## D-007 — Market cap computed as price × basic shares outstanding   (Phase 1)
**Decision:** Market cap = latest price × basic shares outstanding. The provider's market cap is kept
only as a sanity check (warning if they differ by more than 5%).
**Why:** Spec requires each EV component built and shown by us. The check catches share-class or ADR
ratio issues.
**Limitation:** Basic, not diluted shares. A full model uses the treasury stock method on options/RSUs
and converts in-the-money convertibles; yfinance does not provide that detail. For large caps the
difference is usually 0–2%.
**Interview line:** "Banks use fully diluted shares via the treasury stock method. My data source
lacks option tables, so I use basic shares and disclose it."

## D-008 — Balance sheet = most recent reported, price = latest close   (Phase 1)
**Decision:** Debt, cash, minority interest and preferred come from the latest balance sheet (quarterly
if available); the share price is the latest close. Both dates are recorded.
**Why:** Standard practice: the market value of equity is today's price, while net debt can only be
known as of the last reporting date.
**Interview line:** "Equity value is live; net debt comes from the latest filing. That timing mismatch
is accepted market practice."

## D-009 — Cash = cash & equivalents + short-term investments   (Phase 1)
**Decision:** The "cash" deducted in the EV bridge = cash & equivalents + short-term investments. Both
parts are stored separately. Long-term investments are NOT deducted.
**Why:** Short-term investments (treasury bills, deposits under 12 months) are near-cash and could repay
debt tomorrow. Long-term securities are less liquid and their deduction is judgement-based (Apple
holds ~$80bn+ of long-term marketable securities that we do not deduct, which is conservative).
**Interview line:** "I subtract liquid, non-operating cash. Long-term investments are debatable, so I
leave them out and disclose it."

## D-010 — Debt and lease liabilities stored separately   (Phase 1) — treatment decided in Phase 3
**Decision:** We store the provider's total debt (which can include lease liabilities) and the lease part
separately. Whether leases enter EV is decided in Phase 3.
**Why:** Under IFRS 16 (Ferrari and Toyota both report under IFRS) lease costs sit below EBITDA, so EBITDA is
"pre-rent" and lease liabilities belong in EV for consistency. Under US GAAP (Apple) operating-lease
cost stays inside EBITDA, so operating leases should NOT be in EV. Mixing them biases EV/EBITDA.
Keeping both numbers lets us apply either rule.

## D-011 — Missing balance-sheet items default to zero, missing P&L items to blank   (Phase 1)
**Decision:** Missing minority interest, preferred stock, debt or cash → 0 with a warning. Missing
revenue/EBITDA/EBIT/net income → blank (None), which becomes "NM" in the multiples.
**Why:** A balance-sheet item that is not reported usually means the company has none (e.g. Apple has no
minorities). A missing profit figure means we do not know it, and inventing 0 would create a fake
multiple.

## D-012 — NTM = time-weighted blend of current and next fiscal-year consensus   (Phase 1)
**Decision:** NTM = w × FY0 estimate + (1 − w) × FY1 estimate, where w = days left in the current fiscal
year / 365. Uses the consensus mean. Example: Ferrari on 11-Dec-2026 has 20 days left in FY2026 →
5% FY2026E + 95% FY2027E.
**Why:** NTM is a rolling 12-month window starting today; it rarely matches a fiscal year, and peers
have different year ends. Calendarising makes forward multiples comparable.
**Limitation:** yfinance has consensus for revenue and EPS only. NTM EBITDA and EBIT are not available,
so NTM EV/EBITDA and EV/EBIT will show NM until a paid provider is plugged in.

## D-013 — NTM net income = NTM EPS × current shares   (Phase 1)
**Decision:** Derived, since only EPS consensus is available. NTM P/E itself will be price / NTM EPS, so
this approximation affects only the displayed net income, not the multiple.

## D-014 — Currencies tracked per block; minor units normalised   (Phase 1)
**Decision:** Price/market cap, financial statements and estimates each carry their own currency.
Pence-quoted shares (GBp, also ZAc, ILA) are converted to the main unit (÷100) before anything else.
**Why:** Some companies trade in one currency and report in another. HSBC trades in GBp on the LSE
but reports in USD. Ignoring this mixes units and gives multiples that are off by 100x or by the
FX rate.
**Interview line:** "Before any multiple, I make sure the numerator and denominator are in the same
currency. A London listing quoted in pence is a classic trap."

## D-015 — FX: spot rate at a single valuation date for all figures   (Phase 1)
**Decision:** Every amount is converted at the closing spot rate of one date (default: the price date).
If that day has no fixing (weekend/holiday), the latest earlier close is used and its date recorded.
Rates: direct pair → inverse pair → cross via USD.
**Why:** One date keeps the table internally consistent (spec requirement). When a company's price and
financials share a currency, EV and earnings are converted at the same rate, so multiples are
unaffected by FX. Only the displayed sizes change.
**Alternatives:** Average-period rate for P&L items (more precise for flows over a year). Rejected for
simplicity and spec consistency; it matters only for mixed-currency companies.
**Interview line:** "Multiples are currency-neutral if numerator and denominator are converted at the
same rate. FX only matters for presenting sizes in one currency, or when a firm reports in a
different currency than it trades."

## D-016 — Local cache   (Phase 1)
**Decision:** Raw provider responses cached in SQLite (`./cache/comps_cache.sqlite`) for 24h; historical
FX rates cached permanently. `--refresh` forces a re-download.
**Why:** Avoid rate limits and make runs reproducible. Caching the raw data (not the cleaned data) means
methodology changes take effect without re-downloading.

## D-017 — Data-quality flags   (Phase 1)
Warnings attached to each company (shown in output): LTM fell back to annual, stale financials,
missing items assumed zero, provider vs computed market cap mismatch, price/financial currency
mismatch, and **debt > market cap** (typical of captive finance arms: Toyota's ¥43tn debt is mostly
Toyota Financial Services. Banks normally strip that out of industrial comps).
