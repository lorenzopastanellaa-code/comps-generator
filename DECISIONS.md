# DECISIONS

Log of every finance / methodology choice and why. Newest at the bottom.

Format for each entry:

```
## D-XXX — <short title>   (Phase N, YYYY-MM-DD)
**Decision:** what we chose
**Why:** the reasoning, in plain language
**Alternatives considered:** what we rejected and why
**In short:** the decision in one or two sentences
```

---

## D-001 — Swappable data layer   (Phase 1, 2026-12-13)
**Decision:** Every provider returns the same `CompanyData` object (`comps/data/models.py`). yfinance is
one implementation (`YFinanceProvider`); its raw-to-clean mapping (`normalize_yfinance`) is a pure
function. FX sits behind its own `FxProvider` interface.
**Why:** yfinance is an unofficial Yahoo wrapper: free, but can be incomplete, wrong or rate-limited.
Isolating it means a FactSet / Capital IQ / Bloomberg feed can replace it without touching the
multiples or the Excel output.
**In short:** The calculation and output layers never see yfinance, only a standard company record,
so adding a paid provider means writing one new class.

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
**In short:** LTM = last annual + current YTD − prior YTD, equivalent to summing the last four
quarters. It aligns peers with different fiscal year ends.

## D-003 — Revenue = Gross profit + Cost of revenue when "Total Revenue" is missing   (Phase 1)
**Decision:** Revenue preference: provider "Total Revenue" → Gross Profit + Cost of Revenue →
"Operating Revenue".
**Why:** Yahoo's "Operating Revenue" line can leave out revenue streams. Ferrari FY2025: Operating
Revenue €6,825m vs reported net revenues €7,146m (= GP + COGS, which ties to the annual report).
**In short:** Reconciling the provider's revenue to the annual report showed missing revenue lines,
so revenue is rebuilt from gross profit plus cost of sales.

## D-004 — EBIT = reported operating income (not the provider's "EBIT")   (Phase 1)
**Decision:** EBIT = Operating Income as reported.
**Why:** Yahoo's "EBIT" row is pretax income + interest expense, so it includes non-operating items
(equity-method income, investment gains, FX). For Toyota that is ¥5.2tn vs ¥3.8tn operating income
in FY Mar-26. EV is the value of the operating business, so the denominator must be operating
profit.
**Limitation:** Not adjusted for one-offs (restructuring, impairments). A banker would normalise these
from the filings; we flag this as a known limitation.
**In short:** EV belongs to all capital providers and reflects the core operations, so it is paired
with operating income, not a figure that includes non-operating gains.

## D-005 — EBITDA = EBIT + D&A from the cash-flow statement   (Phase 1)
**Decision:** We build EBITDA ourselves: operating income + depreciation & amortisation from the
cash-flow statement (fallback: income-statement "Reconciled Depreciation").
**Why:** D&A is often not a separate line on the income statement (it is embedded in COGS/SG&A), but
it is always added back in the cash-flow statement. The provider's own "Normalized EBITDA" is a
black box and differs from our build (e.g. Ferrari).
**In short:** EBITDA is not a GAAP line, so it is built transparently: operating income plus D&A from
the cash flow statement.

## D-006 — Net income = attributable to common shareholders   (Phase 1)
**Decision:** Use "Net Income Common Stockholders" (after minority interest and preferred dividends).
**Why:** P/E compares the market cap of common equity to the earnings that belong to common
shareholders. Using group net income including minorities would overstate earnings and understate P/E.
**In short:** P/E is an equity multiple, so both numerator and denominator must belong only to common
shareholders.

## D-007 — Market cap computed as price × basic shares outstanding   (Phase 1)
**Decision:** Market cap = latest price × basic shares outstanding. The provider's market cap is kept
only as a sanity check (warning if they differ by more than 5%).
**Why:** Spec requires each EV component built and shown by us. The check catches share-class or ADR
ratio issues.
**Limitation:** Basic, not diluted shares. A full model uses the treasury stock method on options/RSUs
and converts in-the-money convertibles; yfinance does not provide that detail. For large caps the
difference is usually 0–2%.
**In short:** Market practice is fully diluted shares via the treasury stock method. The data source has
no option tables, so the tool uses basic shares and discloses it.

## D-008 — Balance sheet = most recent reported, price = latest close   (Phase 1)
**Decision:** Debt, cash, minority interest and preferred come from the latest balance sheet (quarterly
if available); the share price is the latest close. Both dates are recorded.
**Why:** Standard practice: the market value of equity is today's price, while net debt can only be
known as of the last reporting date.
**In short:** Equity value is live; net debt comes from the latest filing. That timing mismatch is
accepted market practice.

## D-009 — Cash = cash & equivalents + short-term investments   (Phase 1)
**Decision:** The "cash" deducted in the EV bridge = cash & equivalents + short-term investments. Both
parts are stored separately. Long-term investments are NOT deducted.
**Why:** Short-term investments (treasury bills, deposits under 12 months) are near-cash and could repay
debt tomorrow. Long-term securities are less liquid and their deduction is judgement-based (Apple
holds ~$80bn+ of long-term marketable securities that we do not deduct, which is conservative).
**In short:** Only liquid, non-operating cash is subtracted. Long-term investments are debatable, so
they are left out and the choice is disclosed.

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
**In short:** Before any multiple, numerator and denominator are put in the same currency. A London
listing quoted in pence is a classic trap.

## D-015 — FX: spot rate at a single valuation date for all figures   (Phase 1)
**Decision:** Every amount is converted at the closing spot rate of one date (default: the price date).
If that day has no fixing (weekend/holiday), the latest earlier close is used and its date recorded.
Rates: direct pair → inverse pair → cross via USD.
**Why:** One date keeps the table internally consistent (spec requirement). When a company's price and
financials share a currency, EV and earnings are converted at the same rate, so multiples are
unaffected by FX. Only the displayed sizes change.
**Alternatives:** Average-period rate for P&L items (more precise for flows over a year). Rejected for
simplicity and spec consistency; it matters only for mixed-currency companies.
**In short:** Multiples are currency-neutral if numerator and denominator are converted at the same
rate. FX only matters for presenting sizes in one currency, or when a firm reports in a different
currency than it trades.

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

## D-018 — Universe = one primary listing per company   (Phase 2, 2026-12-13)
**Decision:** From financedatabase (~97k listings) we keep ~42k companies: OTC and third-country
venues dropped; per company we keep the home-market listing (else NYSE/Nasdaq, else other);
duplicates collapsed by ISIN, then by normalized name + country (catches ADRs, which have their
own ISIN). A second pass removes duplicates using the provider's current name (DAI.F "Daimler AG"
is today's Mercedes-Benz, MBG.DE).
**Why:** Ferrari has 8 listings and Toyota 17. Counting the same company twice would distort the
peer mean and median. The home listing has the deepest liquidity and the reference price.
**In short:** A comps set is a set of companies, not tickers: cross-listings and ADRs are
de-duplicated and every company is valued off its primary listing.

## D-019 — Classification: same industry first, widen only if needed   (Phase 2)
**Decision:** GICS-style hierarchy from financedatabase. Start with the target's industry; if fewer
than `min_peers` (default 10) pass the size band, widen to its industry group, then its sector.
Never automatically beyond the sector.
**Why:** Same industry = same business model, margins and risks, which is the point of comps. Widening
is the standard banker fallback when the industry is thin, and the match level is shown and scored.
**Limitation:** A standardized classification can't see business models. Ferrari is "Automobiles"
(GM, Ford), but the market values it like a luxury brand (Hermès, Richemont). Fix = manual include.

## D-020 — Size band on live market cap in USD (default 0.25x–4x)   (Phase 2)
**Decision:** Candidate market cap / target market cap must be within the band, after converting
both to USD at the same FX date. financedatabase size labels are used only as a cheap,
deliberately loose pre-filter (2x slack) to limit provider calls.
**Why:** Size drives diversification, liquidity, cost of capital and growth potential, so very
different-sized companies trade on different multiples. 4x either way is a common rule of thumb.
**Limitation:** For mega caps (Microsoft $3.3tn) the band leaves few companies: Oracle, SAP or Salesforce
fall below 0.25x. Bankers relax size for the largest companies (`--band 0.1 10`).

## D-021 — Transparent similarity score (0–100)   (Phase 2)
**Decision:** industry match 40 (same industry) / 25 (industry group) / 10 (sector);
size 20 × (1 − |ln(ratio)| / ln(band edge)); revenue growth 20 × (1 − |gap| / 20pp);
EBITDA margin 20 × (1 − |gap| / 20pp). Missing metric = 0 points for that component. Weights and
tolerances are configurable; every component is shown.
**Why:** A banker picks peers on business mix first, then size, growth and profitability. A weighted
score with visible components makes the ranking explainable ("BYD ranks above Toyota because it is
closer in size"). Log scale for size because 2x bigger and 2x smaller should be equally far.
Missing data earns nothing because we don't reward what we can't verify.
**In short:** The score is a starting point for judgment, not a substitute: industry carries 40%
because business model matters most, and the user can override any pick.

## D-022 — Screening uses the provider's summary ratios   (Phase 2)
**Decision:** For ranking we use one provider call per candidate: market cap, most recent quarter
YoY revenue growth, LTM EBITDA margin. The full EV build-up (Phase 1 logic) runs only for the
final peer set.
**Why:** Screening hundreds of companies with 8 calls each would be slow and hit rate limits. This
mirrors practice: a quick screen on a database, then a detailed spread of the chosen peers.
**Limitation:** Quarterly growth is noisy (base effects, M&A). Provider EBITDA definitions differ from
ours (Ferrari: 34% vs our 39%). Both are good enough to rank, not to value.

## D-023 — Data-quality flags on candidates   (Phase 2)
**Decision:** Flag (do not drop) candidates where (a) provider market cap differs from price × shares
by more than 25% (multi-class shares: Lindt, BYD A/H, Hyundai preferred), and (b) revenue growth
is above 100% (IPO, M&A or a base effect: Anthropic, Micron).
**Why:** These are the cases where screening data is most likely wrong (Lindt's market cap is shown at
~5x its true value), but some are legitimate, so the analyst decides.

## D-024 — Manual overrides   (Phase 2)
**Decision:** `include` adds any ticker regardless of filters (scored, marked manual, always kept);
`exclude` removes a company (all its listings).
**Why:** Peer selection is judgment. The model proposes and the banker decides.

## D-025 — Lease liabilities included in debt by default   (Phase 3, 2026-12-13)
**Decision:** EV uses total debt as reported, including lease liabilities (`include_leases=True`). The
lease amount is shown on its own line; `include_leases=False` (CLI `--exclude-leases`) removes it.
**Why:** For IFRS reporters (most non-US peers) lease costs are below EBITDA, so EBITDA is "pre-rent"
and the lease liability must be in EV to match. For US GAAP companies the provider's total debt
usually excludes operating leases already, so they are not double-counted. Not a perfect match
across GAAPs, but the option and the separate line make the choice visible.
**In short:** EV and EBITDA must be consistent. If rent sits below EBITDA (IFRS 16), the lease
liability belongs in EV; if rent sits inside EBITDA (US GAAP operating leases), it does not.

## D-026 — NM rules   (Phase 3)
**Decision:** A multiple is "NM" (not meaningful) when the denominator is missing, zero or negative, or
when the numerator (EV or equity value) is zero or negative. The reason is stored and shown.
**Why:** A negative multiple has no valuation meaning: a loss-maker at "−20x" is not cheaper than one at
10x. NM rows are excluded from all summary statistics.
**In short:** Negative earnings make the multiple meaningless, not negative: it is shown as NM and
excluded from the statistics.

## D-027 — Outliers flagged, shown, and excluded from summary statistics   (Phase 3)
**Decision:** Caps: EV/Revenue 50x, EV/EBITDA 100x, EV/EBIT 100x, P/E 100x (configurable). A multiple
above its cap is displayed with an asterisk and a flag, and excluded from Max/percentiles/Mean/Median/Min
by default (`exclude_outliers_from_stats=False` keeps it).
**Why:** One 250x multiple (e.g. a company with depressed EBITDA) drags the mean far from where the peer
group trades. The median is robust but the mean and max are not. Showing the value keeps it transparent.

## D-028 — Summary statistics = Excel PERCENTILE.INC   (Phase 3)
**Decision:** Max, 75th percentile, Mean, Median, 25th percentile, Min over valid peer multiples (target
excluded). Percentiles use linear interpolation, identical to Excel's PERCENTILE.INC/QUARTILE.INC.
**Why:** The Excel output will recompute the stats with live formulas, and the Python numbers must
tie out to the cent.

## D-029 — P/E on equity value; NTM P/E = price / NTM EPS   (Phase 3)
**Decision:** P/E numerator = market cap (equity value), never EV. NTM P/E = market cap / (NTM EPS ×
shares), which equals price / NTM EPS.
**Why:** Net income belongs to shareholders only (after interest to lenders and minorities), so it must
be compared with the value of the equity. Mixing EV with net income is a classic error.

## D-030 — Implied valuation: 25th percentile – median – 75th percentile   (Phase 3)
**Decision:** For each multiple, implied value = peer 25th pct / median / 75th pct × target metric.
EV multiples give EV → minus (debt + preferred + minority − cash) → equity → ÷ shares → price.
P/E gives equity first → plus the same bridge → EV. The price is also shown in the target's own
trading currency for comparison with the quote. NM if the target metric is negative or missing.
**Why:** The interquartile range is the standard "football field" bar: it ignores the extremes but
reflects the spread of where peers trade.
**In short:** From EV to equity value, subtract net debt and the other non-equity claims: the same
bridge in reverse.

## D-031 — Currency guard   (Phase 3)
**Decision:** The calc layer refuses (raises `CurrencyMismatchError`) any company whose price, financials
and estimates are not in one currency, and any comps set mixing currencies.
**Why:** Adding a GBP market cap to USD debt, or dividing a JPY EV by USD EBITDA, gives a silently
wrong number. Failing loudly is safer than a plausible-looking error.

## D-032 — Captive finance debt kept as reported, flagged   (Phase 3)
**Decision:** No automatic adjustment; the Phase 1 flag (debt > market cap) carries into the comps flags.
**Why:** Removing a finance arm needs segment balance sheets (debt and its receivables) that yfinance
doesn't provide. Example: Toyota trades at 9.2x LTM P/E, but its EV/EBITDA is inflated to 10.7x by
~$267bn of mostly financial-services debt. The analyst should exclude it or adjust it manually.

## D-033 — Market cap uses ALL share classes (supersedes part of D-007)   (Phase 4, 2026-12-13)
**Decision:** If Yahoo's total share count across classes (`impliedSharesOutstanding`) exceeds the listed
line's count by more than 5%, market cap = price × total shares, and the company is flagged.
**Why:** Found while checking the Excel output: Yahoo's `sharesOutstanding` covers only the listed class.
BYD (H shares 3.7bn of 9.1bn total) showed a market cap of $26bn instead of $65bn; Alphabet would be
halved. Market cap must capture all equity, or EV and P/E are understated.
**Limitation:** Unlisted or other-class shares are valued at the listed line's price (A/H share
premiums, Korean preferred discounts, Lindt's 10:1 participation certificates). Flagged for review.

## D-034 — Balance sheet = latest COMPLETE period   (Phase 4)
**Decision:** Use the latest period where debt and cash are both reported; never combine figures from
different dates. If a newer, incomplete period exists, flag it.
**Why:** Yahoo published Honda's Sep-26 quarter with cash but no debt, so debt silently became 0 and EV
collapsed. Mixing Sep-26 cash with Mar-26 debt would be inconsistent; a slightly older but complete
balance sheet is the lesser evil.

## D-035 — One missing quarter of D&A is estimated   (Phase 4)
**Decision:** D&A per quarter = cash-flow statement, else income statement. If exactly one quarter is
still missing, it is set to the average of the other three (flagged). Two or more missing → EBITDA NM.
**Why:** The cash-flow statement often lags a quarter (GM), which dropped GM from EV/EBITDA, the key
multiple. D&A is stable quarter to quarter, so the estimation error is small, and it's disclosed.

## D-036 — Excel design: one input sheet, one formula chain   (Phase 4)
**Decision:** 'Inputs' holds every hardcoded number in ORIGINAL currency (blue) with its FX rate.
'Comps' is formulas only (black): FX conversion → market cap → EV bridge → multiples → statistics →
implied valuation. Assumption levers on 'Comps' (blue, yellow fill): lease switch and outlier caps.
Summary stats read a visible "statistics basis" block (multiple if valid and ≤ cap, else blank) with
plain MAX / PERCENTILE / AVERAGE / MEDIAN / MIN. Outliers shaded by conditional formatting tied to the
cap cells. 'Peer Selection' documents the screen (model outputs pasted as values).
**Why:** Keeping the original currency on the input sheet means a banker can check any number against
the company's own report, and FX is visibly applied. One-directional flow makes the model auditable.
The helper block avoids array formulas, which recalculate unreliably outside Excel and are hard to
audit, while keeping NM/outlier exclusion fully live.

## D-037 — Workbook verified by recalculation, not by inspection   (Phase 4)
**Decision:** Tests recalculate the exported workbook with a pure-Python Excel engine (`formulas`) and
require every EV, multiple, statistic and implied price to equal the Python calc to 1e-9, with zero
formula errors, and that changing an input / lever flows through to the stats.
**Why:** A formula can evaluate without errors and still point at the wrong row. Two independent
implementations (Python and Excel) agreeing is the strongest check available.

## D-038 — "Number of peers" also sets how far the classification widens   (Phase 5, 2026-12-13)
**Decision:** In the app and CLI, choosing N peers sets both the list length and the funnel's minimum
(`min_peers = N`): stay at industry level if N peers pass the size band there, widen to industry group
and then sector only if needed.
**Why:** A banker asking for 6 peers wants the 6 closest, not 6 picked from a sector-wide pool. Asking
for 20 should widen the search rather than return a short list. The funnel table shows where it stopped.

## D-039 — Two-step flow: screen peers, then value them   (Phase 5)
**Decision:** The UI and CLI separate (1) peer screening, which uses region, size band and number of
peers, from (2) the valuation build, which uses reporting currency and lease treatment. The user edits
the peer list in between: unticked peers are dropped, and added tickers go through the same screen and
score (labelled "manually added"), so their fit is visible. Valuation settings can change without
re-screening; the app flags when the table on screen is out of date.
**Why:** It matches how comps are built in practice: agree the peer set, then spread the numbers.
Judgment calls (e.g. Ferrari vs luxury) stay with the user and remain visible in the Peer Selection
sheet. Screening is the slow step, so it only runs when its inputs change.

## D-040 — One engine, three front ends   (Phase 5)
**Decision:** The app, CLI and Excel export all call `comps.pipeline` and the display helpers in
`comps/ui/view.py`. Nothing is recalculated in the UI layer.
**Why:** The number on screen, in the terminal and in Excel must be the same number. Tests check that
the downloaded workbook is identical to the saved one.

## D-041 — When peers are scarce, widen the classification (and say so)   (Phase 6, 2026-12-13)
**Decision:** If fewer than N same-industry companies fall within the size band, the funnel widens to
industry group and then sector, keeping the size band fixed. A visible warning states how many
same-industry peers existed and suggests a wider band or fewer peers.
**Why:** Size and business model both matter; the spec puts classification first with sector as the
fallback, and keeps the size band as a user setting. Seen in the five-region test: only 3 automakers
are within 0.25x–4x of Toyota, so retailers entered the list. The alternative (widen the size band
before the classification) keeps peers in the industry but mixes very different sizes. It is a
judgment call, so the tool surfaces it instead of deciding silently.

## D-042 — Daily snapshots are full, independent re-runs   (Phase 7, 2026-12-13)
**Decision:**
- Each weekday the workflow re-runs the whole pipeline for each watchlist company (peer screening
  included), with that day's prices and FX rates, and saves the workbook in a dated folder.
- A failed ticker is retried once. If it still fails, the previous good file stays in `latest/`,
  labelled stale with its date and the error, instead of disappearing.
- Dated folders are kept for 30 days.

**Why:** A snapshot should be the analysis you would have produced that day. Freezing the peer set
would hide new listings, delistings and companies moving in or out of the size band. The trade-off:
two snapshots differ through market moves *and* peer changes, so each file carries its own Peer
Selection sheet for traceability. Showing yesterday's file clearly labelled beats showing nothing when
Yahoo rate-limits one request. 30 days bounds the working tree; git history still keeps everything.

## D-043 — EV/EBITDA outlier cap lowered from 100x to 50x   (Phase 8A, 2026-12-13)
**Decision:** The default outlier cap for EV/EBITDA is 50x (EV/Revenue 50x, EV/EBIT and P/E 100x are
unchanged). The cap stays editable on the Company Data sheet; Python and Excel share the same default.
**Why:** Above ~50x EBITDA a multiple usually reflects depressed or near-zero EBITDA rather than how the
market values the business, and one such peer can drag the mean. 50x is a common desk convention.
The trade-off: genuine high-growth names can be flagged, which is why the cap is a visible lever.

## D-044 — Excel layout: four sheets, colour only where it carries meaning   (Phase 8A, 2026-12-13)
**Decision:**
- Sheets: Comps (the table), Implied Valuation (with football field), Company Data (all inputs plus
  the FX conversion and EV build-up), Notes (sources, definitions, FX rates, data dates).
- Colour rules: blue = input and black = formula; target green below / red above the peer median;
  growth and margins green / red; amber + `*` = outlier; grey italic = NM. All of these are conditional
  formatting, so they update when an input changes. The web app uses the same palette (`comps/style.py`).
- The football field is a scatter chart with horizontal line segments (25th to 75th percentile price)
  rather than a stacked bar chart, so the current share price can be a true vertical line on the same axis.

**Why:** It mirrors how banks lay out a comps book: the main page stays clean and printable; the audit
trail (inputs, bridge, sources) sits behind it. Colour that means nothing makes the meaningful colours
harder to see. A stacked-bar football field cannot place a vertical price line without a secondary-axis
hack that breaks when the range changes.

## D-045 — Curated peer sets override the algorithm for known misclassifications   (Phase 9A, 2026-12-13; default changed by D-051)
**Decision:**
- `peers_overrides.yaml` maps a target ticker (plus aliases, e.g. `RACE` → `RACE.MI`) to a hand-picked
  peer list with a label and a written rationale. When one exists it is the default peer set; the
  screening algorithm stays available as the alternative ("Auto-selected" in the app,
  `--peer-set auto` on the CLI) and as the fallback for every ticker without an entry.
- Curated peers still go through the market-data check and the same score, so their fit is visible.
  A curated peer with no data is dropped with a warning rather than silently.
- Curated peers are marked "Curated" in the app and "‡" in Excel, and the rationale is printed in the
  Comps header and the Peer Selection sheet.
- First entry: Ferrari → Hermès, LVMH, Richemont, Moncler, Kering, Brunello Cucinelli, Porsche.

**Why:** Standard classifications put Ferrari with volume automakers, which no analyst would use. An
algorithm cannot learn "luxury" from industry codes, so the judgment is written down, sourced and
switchable rather than buried. Keeping the auto set one click away lets the reader see how much the
answer depends on the peer choice (EV/EBITDA median 12.0x curated vs 17.6x on only 2 automakers once
captive-finance names are excluded, D-047).
**In short:** The algorithm proposes, a written rationale overrides, and both stay visible.

## D-046 — Sanity check: warn when the peer set implies a price far from the market   (Phase 9A, 2026-12-13)
**Decision:**
- Central implied price = the median, across all multiples with a valid result, of the share price
  implied by the peer *median* multiple. Gap = central price / market price − 1.
- If |gap| > 50% a warning appears in the app, the CLI and as a red banner on the Implied Valuation
  sheet. The threshold is an editable input (Company Data C10); the banner is a live formula.
- Tested on liquid large caps with clean peer sets (ASML, Union Pacific, Procter & Gamble: gaps of
  −6% to −8%) against misfits (Ferrari on automakers −75%, Visa screened against banks −59%).

**Why:** A comps range that sits 50% away from where the stock trades is more likely to say something
about the peers than about the company. Using the median across multiples stops one odd multiple
(e.g. a P/E distorted by a tax item) from triggering it. 50% is wide on purpose: premium names such as
Ferrari legitimately trade well above good peers (−45% on the luxury set), and the banner should flag
a broken peer set, not a premium.
**In short:** A warning, not a correction: it tells the reader to check the peers before using the range.

## D-047 — Captive finance: flag and exclude EV multiples, keep P/E   (Phase 9A, 2026-12-13)
**Decision:**
- `captive_finance.yaml` lists companies with large consolidated lending arms (GM Financial, Ford
  Credit, Toyota Financial Services, BMW, Mercedes, Volkswagen, Porsche, Hyundai Capital, Deere, CAT,
  CNH, PACCAR, Daimler Truck, Volvo, Harley-Davidson, Mahindra and others).
- For these, EV/Revenue, EV/EBITDA and EV/EBIT are still shown but marked "†" (amber) and excluded from
  the peer statistics. P/E is kept: equity value and net income already include the finance arm on
  both sides.
- The exclusion is a live 0/1 input per company on the Company Data sheet, so a user who disagrees can
  switch it off and the statistics update.

**Why:** Consolidated debt includes the finance arm's borrowings (often more than half of group debt),
but EBITDA counts its interest income above the line, so EV/EBITDA is overstated, sometimes 2–3x.
Bankers fix this by valuing the industrial business alone (industrial net debt, industrial EBITDA).
Yahoo Finance gives only consolidated balance sheets, with no segment split (checked for GM and Ford),
so the industrial EV cannot be built from this source. Leaving the multiples in would be wrong;
silently deleting them would hide the problem. Flag + exclude is the defensible middle.
Limits: the list is maintained by hand; companies with small finance arms (e.g. Ferrari Financial
Services) are not listed because the effect is immaterial.
**In short:** Consolidated EV for an automaker includes a bank; when the bank can't be stripped out, the
EV multiples are shown but not used.

## D-048 — Excel polish: hide what is empty, name what is referenced, fit every column   (Phase 9A, 2026-12-13)
**Decision:**
- Multiple columns that are NM for every company (NTM EV/EBITDA and EV/EBIT, no consensus in the source)
  are hidden on the Comps sheet and their rows hidden on Implied Valuation, with a note naming them.
- Helper columns (statistics basis and the captive flag) are grouped and hidden; the outline "+" unhides them.
- The target equity bridge on Implied Valuation uses named cells `NetDebt`, `SharesOut` and `FX`, so
  implied price formulas read `=(EV-NetDebt)/SharesOut/FX`.
- Column widths are computed from the widest *formatted* value each cell will show (including KRW, JPY
  and IDR figures in the billions), with a test that recalculates the workbook and fails if any column
  is narrower than its content (no `####`).
- Real-Excel check (Excel for Mac): 0 error cells; editing the sanity threshold and an outlier cap
  updated the medians, implied prices, chart and banner as expected.

**Why:** Empty columns and helper maths add noise without information. Named cells make the bridge
formulas readable by someone checking them. `####` in a deliverable looks broken, and the risk is
highest for currencies with large nominal values, so it is tested rather than eyeballed.

## D-049 — Peer-selection benchmark: cited reference sets, fixed hold-out, three metrics   (Peer redesign Step 1, 2026-12-14)
**Decision:**
- 32 companies in `benchmark/reference_peers.yaml`, chosen to include hard cases (label misleads:
  Ferrari, Tesla, Nintendo; conglomerates: Berkshire, Siemens, Sony; captive finance: CAT, Porsche).
- Each reference peer set comes from a public document of the company itself, with URL, document name
  and a quoted excerpt. Order of preference: (1) an industry peer group the company names (TSR group,
  competitor list, share-price comparison); (2) the compensation peer group from the proxy / annual
  report, sector sub-group when given; (3) none. With (3) the company is kept for the valuation-fit
  metric only. No set is written from memory. Unlisted names (Codelco, JLR) are kept but marked unlisted.
- Hold-out: a ticker is held out when `sha256(ticker) mod 3 == 0` (9 of 32). The rule is fixed in
  advance so tuning in Step 2 cannot pick its own test set.
- Metrics, at k = 10: precision = reference hits / peers returned; recall = hits / reference peers
  that exist in our universe; valuation fit = ln(target multiple / peer median) for EV/EBITDA LTM,
  EV/Revenue LTM and P/E NTM, summarised as median |ln| and share of tickers off by more than 2x.
- Each missed reference peer gets one reason, the first funnel step that dropped it (not listed → not in
  universe → different sector → tier not reached → no market data → outside size band → ranked below 10).

**Why:** A redesign needs a yardstick that the person tuning it did not write. Company filings are the
closest objective source. Pay groups are partly chosen by size and talent market rather than business
model, so results are always reported separately by reference type. Valuation fit is measured for the
reference sets too, so "the algorithm disagrees with the filing" is not automatically counted as an error.
Limits: one source (Unilever TSR group) could not be re-read (site blocks downloads) and is marked
`verified: false`; market data is a single Yahoo snapshot.
**In short:** Peer quality is scored against each company's own filings, on a hold-out the tuning never sees.

## D-050 — Keep the Streamlit app awake with a scheduled real-browser visit   (2026-12-14)
**Decision:** a GitHub Actions workflow (`keep-awake.yml`, every 4 hours plus manual runs) opens the
live app in headless Chromium, presses the wake-up button if the sleep screen shows, and fails if the
app heading does not appear within 3 minutes. Stay on Streamlit Community Cloud rather than a separate
API host (the Phase 9B plan in `docs/ARCHITECTURE.md` is kept as a record, not pursued).

**Why:** Community Cloud is free and a single deploy, but it sleeps apps without traffic, and waking
one takes about a minute that a first-time visitor should never have to sit through. Only a browser
session counts as traffic, so a `curl` ping would not work. Every 4 hours is comfortably inside the
inactivity window while using about 6 short runner jobs a day. The job fails loudly instead of
silently, so an outage (or a change to the sleep screen's wording) reaches the owner by email.
Limits: GitHub may delay scheduled runs at busy times; the check relies on the sleep button's label
and the app's title, both constants at the top of `scripts/keep_awake.py`.
**In short:** a robot visitor every 4 hours, so real visitors never meet the sleep screen.

## D-051 — Two-stage peer selection, business model first; curated sets only on request   (Peer redesign Step 2, 2026-12-14)
**Decision:**
- **Stage 1, candidate pool, without market-data calls.** Routes: (a) the 100 companies whose business
  description is closest to the target's; (b) the closest 40 in the same industry and 20 in the same
  industry group; (c) "peer-of-peer": the 8 closest descriptions to each of the target's 10 nearest
  matches. Routes (a) and (c) search the target's sector plus adjacent sectors (`ADJACENT_SECTORS`,
  a fixed 11-sector table, symmetric pairs). The pool is capped at 150 by a pre-score (description +
  classification). Every candidate records the route that found it ("Found via" in the app and Excel).
- **Description similarity:** financedatabase business descriptions (41,381 of 41,886 companies),
  embedded with `BAAI/bge-small-en-v1.5` (384 dimensions), stored as int8 (~11 MB), rebuilt weekly
  (only changed descriptions) by `embeddings.yml` and published as a release asset. The app only loads
  the vectors; it never runs the model. Similarity is rescaled per target: 1 = its nearest neighbour,
  0 = the median company in scope, because raw cosine levels differ by industry.
- **Stage 2:** live market cap in a relaxed band, 0.1x–10x (was 0.25x–4x); size is now a score
  component instead of a gate. Score = business 42 + classification 11 + EBITDA margin 21 + size 21
  + growth 5 (D-052).
- **Without vectors** (download failed, or the target has no description) the screen still runs on
  classification and financials and says so in a warning.
- **Curated peer sets (D-045) are no longer the default** for any ticker. `peers_overrides.yaml` stays
  as an explicit, labelled option ("Luxury peers (curated)" in the app, `--peer-set curated` in the
  CLI, `&set=curated` in links). Default = the automatic screen for every company.

**Why:** Step 1 (D-049) showed the classification gate caused most misses: 185 reference peers were
removed by the industry label vs. 87 found, and Ferrari's luxury peers were never even screened. A
description describes what a company does, independent of its label. bge-small was chosen over
all-MiniLM-L6-v2 on stage-1 recall (share of filing-named competitors among the 100 nearest
descriptions: 58% vs 42%). Adjacent sectors are limited to pairs GICS itself has moved companies
between, so the pool widens where business models genuinely cross without screening the whole market.
A curated set applied silently by ticker is a per-ticker rule in code; the user's brief rules that out.
**In short:** find candidates by what companies do, then rank them on how they make money.

## D-052 — Score weights tuned on the benchmark's tuning split, checked on the hold-out   (Peer redesign Step 2, 2026-12-14)
**Decision:** `python -m comps.peers.tune collect` screens each benchmark company once and saves every
candidate's raw inputs; `grid` re-scores them under 1,728 weight combinations (business 20–50,
classification 0–30, margin 10–30, growth 0–10, size 5–20, margin tolerance 10–20pp), weights always
rescaled to 100. Objective on the tuning split only: mean of (precision@10 + recall@10)/2, industry
reference sets weighted 2x pay peer groups. Ties within 0.005 go to the set closest to the starting
weights. Chosen: grid point 40/10/20/5/20 with a 20pp margin tolerance, rescaled and rounded to
42/11/21/5/21.

Results (`benchmark/results/step2_tuning/tuning.json`, `step2_after/comparison.md`):

| | Objective before tuning | After |
|---|---|---|
| Tuning split (16 companies with references) | 0.40 | 0.44 |
| Hold-out split (9) | 0.33 | 0.36 |

**Why:** 16 companies is a small sample, so the grid is coarse, near-ties favour the prior, and the
hold-out is reported, not optimised. Valuation fit is measured after the choice, not used in it,
to avoid tuning peers to make the target look fairly priced.
**In short:** weights chosen on one half of the benchmark and checked on the other half; no per-ticker rules.

## D-053 — One listing per company: third-country receipts and cross-listings dropped by venue rules   (Peer redesign Step 2, 2026-12-14)
**Decision:** the universe keeps a company's home listing, or its primary US listing, and nothing else.
A listing in a third country (neither the company's home country nor the US) is dropped when one of
four general rules says it is a receipt or a cross-listing:
- the name says so (ADR, CDR, DRN, depositary receipt);
- the venue only carries foreign companies as receipts or cross-listings (`CROSS_LISTING_SUFFIXES`:
  B3's BDR segment `.SA`, Cboe Canada `.NE`, Mexico's international segment `.MX`, Buenos Aires
  `.BA`, Santiago `.SN`, Lima `.LIM`, Vienna `.VI`, Frankfurt and the German regional floors);
- the ticker is an LSE international code (`0XXX.L`);
- the line repeats its own company's home or US listing: same name once spaces are ignored
  ("ExxonMobil" = "Exxon Mobil"), or the same ticker root as a US listing of a company from the same
  country whose name starts the same way (Canadian CDRs reuse the US ticker).

Also: share-class words ("Class A", "Series C") are ignored when matching names, so Alphabet's and
Berkshire's two lines collapse into one company; preferred-share lines (name says "preferred", has a
coupon like "5.5%", or the symbol has "^") are not equities for this purpose and are dropped. The
cached universe files are versioned (`universe_v2.parquet`) so an old cache is never read with the
new rules. Result: 41,886 → 39,842 companies.

**Why:** the Step 2 benchmark showed Ferrari's peers including `H1TH34.SA` (a Brazilian receipt of a
Chinese hotel group) and NVIDIA's including `MA.NE` (Mastercard's Canadian receipt). A receipt is the
same company at a thinner price, often with a different share ratio, so its market cap and multiples
are noise and it can crowd out a real peer. The rules describe venues and instruments, not tickers, so
they also cover receipts nobody has looked at. Home listings of the *venue's own* companies are
untouched (a Brazilian company on `.SA` is a home listing, not a third-country one).
Limits: where the data lacks the US line (Roku), the remaining third-country line is kept as the
company's only row; companies with two home share classes keep the first in the existing tie-break
(Swedish A shares, Airbus on Xetra).
**In short:** one row per company, its real listing; receipts are recognised by where and how they trade.

## D-054 — Screening market cap reconciled against price × shares   (Peer redesign Step 2, 2026-12-14)
**Decision:** at screening time the provider's market cap is checked against the listed line
(`reconcile_market_cap`):
1. within 25% of price × listed shares → provider figure, no flag;
2. otherwise, if it equals price × *total* shares across all classes (within 5%) → that figure, flag
   "market cap covers all share classes (N.Nx the listed line), each valued at this line's price";
3. otherwise, gap below 2x → price × listed shares, flagged;
4. otherwise (gap of 2x or more that no share count explains) → **market cap not reliable**: the
   company is left out of the scoring and listed in its own funnel step ("Market cap reliable") and
   in a warning. A manually added ticker is still honoured.

**Why:** the trigger was Formula One Group (`FWONA`), whose provider market cap is 10.3x price × the
shares of the listed line, and Hyundai (`005380.KS`) at 1.29x. Checked against all 274 cached
companies with a gap above 25%: in every one the provider figure equals price × total shares exactly.
FWONA's $28bn is right (about 250m shares across Series A, B and C; Series A alone is about 24m), and
Hyundai's gap is its preferred shares. Replacing these with price × listed shares would understate
the company by the same factor (FWONA would become $2.7bn), which is the opposite of D-033's rule
that market cap covers all share classes. So the multi-class case keeps the all-class figure and says
so; exclusion is reserved for a gap nothing explains. No company in today's cache falls in case 4.
The simplification is stated in the flag: unlisted classes are valued at the listed line's price.
**In short:** a big gap is usually other share classes and is kept, labelled; an unexplained one is excluded, visibly.

## D-055 — Automatic size floor for the largest companies   (Peer redesign Step 2, 2026-12-14)
**Decision:** the lower edge of the size band is never above **$50bn** (`PeerConfig.size_floor_usd`).
For a $4tn company the default band's lower edge (0.1x) would be $400bn; it becomes $50bn. The
funnel's size step says "size floor applied: lower edge $50bn instead of $…bn (0.1x), so the largest
companies still have a peer pool", and the same note is in the Excel Peer Selection sheet and the
target line. Size points are computed on the band actually applied. The floor only applies when the
lower multiple is the default 0.1x or looser; a user who deliberately sets a tighter band (say 0.8x)
keeps it.

**Why:** with the 0.1x edge Microsoft had only 6 candidates in the band, so its table depended on the
user finding the slider. $50bn is roughly where "large, liquid, globally covered" starts and leaves
the largest companies 50+ candidates in the band (Microsoft 56, Apple 57, NVIDIA 53). Effect on the benchmark: Microsoft
6 → 10 peers, precision 0.83 → 0.90, recall 0.38 → 0.69. The cost: Apple's set now includes Intel,
AT&T, Cisco and Verizon, and its EV/EBITDA gap to the peer median widens (log gap +0.52 → +0.87).
That is the honest picture, since nothing the size of Apple has Apple's margins and growth, and size
closeness still ranks the candidates. An adaptive floor (widen only until ~10 candidates pass) was
considered and left for review: it is harder to explain in one line.
**In short:** the biggest companies get a peer pool automatically, and the screen says it did so.

## D-056 — Search by company name: ranked matches, never a silent guess   (Peer redesign Step 2, 2026-12-14)
**Decision:** one box in the app and one argument in the CLI accept a company name or a ticker
(`comps/peers/search.py`, `NameIndex`). The index is built once from the universe already in memory
(names, tickers, alias listings), cached, with no network call and no new data source. Matching is
case- and accent-insensitive and ignores legal suffixes and share-class words.
- **Tiers, best first:** exact ticker · exact name · name starts with the query (or the ticker
  without its exchange suffix) · every word is in the name · start of a word still being typed ·
  small typos (Damerau-Levenshtein: none under 5 letters, 1 under 9, 2 from 9).
- **Inside a tier:** larger companies first (financedatabase size bucket), primary listing before
  the US one (Ferrari → `RACE.MI` before `RACE`).
- **Suggestion format:** "Ferrari N.V. — RACE.MI · Borsa Italiana · Italy · large cap".
- **When it resolves on its own:** a ticker typed exactly (as before); or the best tier (exact,
  prefix, all words) holds one company, or one in a higher size bucket than every other ("nestle" →
  Nestlé S.A., not Nestlé Malaysia). The choice is always shown with the other matches.
- **When it asks:** several companies of similar size ("porsche" → Porsche AG and Porsche SE), a
  typed ticker root that is also the start of a larger company's name ("ferr"), or only partial or
  typo matches ("ferari" lists Ferrari, it does not run it).
- An unknown input is passed on as a ticker only if it looks like one (short code, or with a digit,
  dash or suffix), so "google" says "no match" instead of failing at the data provider.
- Links keep the resolved ticker (`?ticker=RACE.MI`). CLI: `python cli.py ferrari` resolves and
  prints what it chose; an ambiguous query prints the matches and exits with code 3.

**Why:** a visitor knows "Ferrari", not "RACE.MI". Resolving by size alone would silently pick the
wrong company for names shared by a parent and a subsidiary, so the rule is conservative: resolve
only when one company clearly dominates, and show the alternatives either way. Index build is about
0.8s for 39.8k companies; a lookup is a few milliseconds (30–50ms when the typo search runs).
Limit: Streamlit's text box reports its value on Enter, so matches appear on submit, not on each
keystroke. A live dropdown needs a custom component and is left to the interface redesign.
**In short:** type a name or a ticker; the tool says which company it understood, and asks when unsure.

## D-057 — Landing company is Unilever; Ferrari becomes a labelled case study   (Peer redesign Step 2, 2026-12-14)
**Decision:** the app opens on `ULVR.L` (`DEFAULT_TICKER` in `comps/ui/view.py`). A one-click example,
"Case study: Ferrari — auto vs luxury peers", opens `RACE.MI` with the peer-set toggle visible. The
button comes from a `case_study` label in `peers_overrides.yaml`; any company with a curated set can
carry one. The screen itself has no per-ticker logic.

**Why:** with curated sets no longer the default (D-051), Ferrari's automatic top three are Maruti,
GM and Hyundai: a fair illustration of a hard case, a poor first impression. The default should be a
company where the automatic screen is strong on the benchmark. Candidates:

| | Precision@10 | Recall@10 | Target vs peer median: EV/EBITDA · EV/Revenue · P/E |
|---|---|---|---|
| ULVR.L | 0.80 | 0.47 | −24% · −24% · −26% |
| ASML.AS | 0.50 | 0.25 | +27% · +40% · +22% |

Unilever is clearly better on precision and recall. Valuation fit is close (ASML is a little nearer
on EV/EBITDA and P/E, Unilever on EV/Revenue and on its worst multiple), so precision decided.
Note: the daily refresh uses the automatic screen for every watchlist company, Ferrari included.
**In short:** open on a company the screen handles well; show Ferrari as the example of why peer choice matters.

## D-058 — Comparability check: one banner, fundamentals plus valuation evidence   (Peer redesign Step 3, 2026-12-14)
**Decision:** `comps/calc/comparability.py` (`assess_comps` after the build, `assess_screen` on screening
data before it) returns one verdict, **ok / caution / poor**, with its reasons. It replaces the separate
D-046 warning in the app and the CLI; the Excel file shows the verdict (assessed at export) next to its
live D-046 formula.
- **Lines of evidence:** EBITDA-margin gap between the target and the peer median (flag at 15
  points); revenue-growth gap (20 points); valuation gap, the median across EV/EBITDA LTM, EV/Revenue
  LTM and P/E NTM of target multiple ÷ peer median (flag at 2x or 0.5x, extreme at 3x); and the D-046
  implied-price gap, flagged exactly when D-046 flags it (50% by default, the editable Excel cell),
  extreme only when the implied price is also 3x away from the market price.
- **Poor:** a fundamentals gap and a valuation-side gap together, or an extreme valuation-side gap alone.
  **Caution:** one line of evidence alone, or too little data to judge (fewer than 3 peers, or fewer
  than 2 lines measurable). **Ok:** enough data and nothing flagged. Missing data is never shown as ok.
- On screening data alone, a margin gap and a growth gap together are poor; one of them is caution.
- The banner names the other peer sets available for the company (D-059).

Calibration (`benchmark/results/step3/comparability.md`): thresholds chosen on the tuning split from a
coarse grid, hold-out computed once.

| Peer set | Split | n | ok | caution | poor |
|---|---|---|---|---|---|
| Automatic | Tuning | 23 | 17 | 5 | 1 |
| Automatic | Hold-out | 9 | 4 | 3 | 2 |
| The company's own named peers | Tuning | 16 | 9 | 5 | 2 |
| The company's own named peers | Hold-out | 9 | 3 | 5 | 1 |

**Why:** a valuation premium alone does not prove the peers are wrong: Ferrari trades at 2.7x its
automaker peers, and companies often trade far from the peers they name themselves. A margin or
growth gap is direct evidence of a different kind of business. So "poor" needs two independent lines
to agree, or a gap so large that no premium explains it; growth alone only reaches caution because it
is noisy (a spin-off or an acquisition moves it). The implied-price line reuses D-046's threshold so
the app and the Excel formula can never disagree about the same number. A set the company names
itself is the false-alarm test: 3 of 25 come out poor, none of the 9 competitor lists (the three are
pay peer groups with a 27–34 point margin gap). The sample is small: one company is 11 points of any
hold-out rate.
**In short:** one banner, three levels; a premium alone is a caution, mismatched fundamentals plus an unexplained valuation gap is a poor fit.

**Amended after the pre-merge review (2026-12-14):**
- **Banks and insurers.** For a financial target the valuation line uses P/E NTM only (P/E LTM when NTM
  is not measurable); EV/Revenue does not vote, because enterprise value means little when deposits
  and policy liabilities are operating items. A target is financial when its sector is financial and
  its industry is a bank, insurer, capital-markets, mortgage or thrift business; if the provider gives
  no sector, when neither the target nor most peers have an EBITDA. Payments companies and asset
  managers keep the EV multiples; a loss-making company is not "financial" (a negative EBITDA is still
  an EBITDA). The implied-price line keeps the D-046 trigger for every company, so the app and the
  Excel formula still agree; for a financial target its text adds that the median includes
  enterprise-value multiples and quotes the P/E-implied price. Aligning D-046 itself for financial
  companies (engine and Excel formula) is a known follow-up.
- **Implied equity value at or below zero.** When net debt exceeds the peer-implied enterprise value
  the implied share price is zero or negative. That is by definition more than 3x below the market,
  so it is an extreme gap (poor), with the text "the peer multiples imply an equity value at or below
  zero". The first version took a logarithm of that number and crashed for such companies (SoftBank,
  AMP). Zero, negative, missing or infinite inputs now leave a line unmeasured instead of raising.
- No benchmark verdict changed (49 company and peer-set combinations re-run).

## D-059 — Two alternative peer sets, built by general rules from the screened candidates   (Peer redesign Step 3, 2026-12-14)
**Decision:** next to the automatic list the user can switch to up to two alternatives
(`comps/peers/alternatives.py`), each a different way of choosing from the candidates the screen has
already scored (no new market-data calls, so switching is instant):
- **"Same industry, closest size"** (`industry`): the classic classification-first screen. Same
  industry, nearest market cap first; the industry group fills in when there are too few.
- **"Similar margins and growth"** (`profile`): ranked by EBITDA-margin closeness (weight 2) and
  revenue-growth closeness (weight 1), any sector in the pool, provided the business description is
  at least 0.25 close on the screen's scale; description closeness breaks ties.
- A set is offered only when it has at least 5 peers and at least max(3, 30% of n) names that are
  not in the automatic list. Manual additions stay in every set. Curated sets (D-045) are unchanged.
- Each set carries a one-sentence "how it was built", shown in the app, the CLI and the Excel file.
  Keys work everywhere a peer set is chosen: `--peer-set industry`, `&set=profile`.
- A third rule, closest business description only, is built but not offered by default.

Evidence (`benchmark/results/step3/alternatives.md`), precision@10 / recall@10 against the reference sets:

| Set | Tuning (16) | Hold-out (9) | Median EBITDA-margin gap | Median growth gap |
|---|---|---|---|---|
| Automatic | 0.41 / 0.36 | 0.38 / 0.34 | 4.0 pts | 5.8 pts |
| Same industry, closest size | 0.35 / 0.31 | 0.25 / 0.20 | 8.2 pts | 8.1 pts |
| Similar margins and growth | 0.31 / 0.30 | 0.26 / 0.19 | 3.2 pts | 4.5 pts |

**Why:** the automatic score blends five signals; an analyst sometimes wants one view on its own.
Neither alternative beats the automatic list against the reference sets, so the automatic list stays
the default and the alternatives are labelled as different views, not better ones. They add distinct
information (they share about 3 of 10 names with each other and about 5 with the automatic list),
and the profile set has the smallest margin and growth gaps. The description-only set is not offered:
the description already carries 42 of the 100 score points, and its peers' margins are the furthest
from the target's. Availability on the 32 benchmark companies: industry 28, profile 26, at least one
31. The profile parameters were chosen on the tuning split only.
**In short:** two extra, clearly labelled ways to cut the same candidates; the automatic list remains the default.

## D-060 — LTM never sums a year-to-date quarterly column   (Peer redesign Step 3, 2026-12-14)
**Decision:** some companies' quarterly statements at the provider hold year-to-date (cumulative)
figures in a "quarter" column. `build_ltm` now detects this from the annual statement: a column is
year-to-date when Q3 + Q4 equals the fiscal year, when Q2 + Q3 + Q4 equals it, or when Q4 equals the
full year (2% tolerance). If one of the four LTM quarters is such a column, LTM falls back to the
latest fiscal year with the flag "LTM uses the latest fiscal year: the quarterly columns hold
year-to-date (cumulative) figures".

**Why:** found while checking an implausible margin in the comparability calibration. Konami's
December column holds nine months (353bn yen, against 127–141bn for a real quarter), so summing four
"quarters" gave LTM revenue of 801bn against 577bn reported, 39% too high, and EV/Revenue 28% too
low. A scan of the cache (476 companies downloaded, 410 of them with both the annual and the quarterly
income statement, 379 with four usable quarters) found this one case; the rule is
general and has a test against false positives on ordinary March year-ends. A fiscal year that is a
few months old is a smaller error than revenue counted twice.
Not changed: reported one-offs stay in LTM EBIT (Renesas's September 2026 quarter carries a gain of
about 450bn yen inside operating income, so its LTM EBITDA margin shows 64% against about 30%
underlying). That is the "reported, not adjusted" limit already stated in the README; a visible flag
for such cases is the next hardening step.
**In short:** a nine-month figure is never added up as if it were a quarter.

**Amended after the pre-merge review (2026-12-14):** the arithmetic identity alone also holds for
honest companies, so a column is now treated as year-to-date only when all of these hold: the identity
(Q4 = year, Q3 + Q4 = year, or Q2 + Q3 + Q4 = year, within 2%); the suspect column is more than 1.5x
the other quarters in the identity (a nine-month column is about 3x a quarter); the fiscal year is a
normal twelve-month year (year-end dates 350 to 380 days apart); and the evidence comes from the
latest fiscal year with quarterly data, which must still cover the quarters in the LTM sum.
Why: a company with a tiny first half has Q3 + Q4 = year without any cumulation; after a fiscal-year
change three real quarters add up to a nine-month stub "year", and the fallback then showed nine
months as LTM; and a match in one old year switched quarterly LTM off for good. Replayed over the 476
cached companies, Konami is the only company on the fallback before and after; the three false
positives are covered by synthetic tests.

## D-061 — Name search hardened after an independent review   (Peer redesign Step 3, 2026-12-14)
**Decision:** the review of D-056 found inputs that resolved silently to the wrong company. The
resolution rules now also say:
- A ticker root that belongs to a company as large as, or larger than, the best name match makes
  the query ambiguous (`VOW`: Vow ASA by name, Volkswagen by ticker; both are listed).
- A query needs at least one real word (two letters, not a legal or generic term) to resolve by name.
  Digits never match names; a digits-only input resolves only when exactly one company has that
  ticker root (`0700` → 0700.HK; `7203` lists Toyota and a Saudi company). `1`, `group`, `holdings`
  find nothing instead of a random company.
- Words in brackets stay searchable: "nestle malaysia" finds Nestlé (Malaysia), and a company's
  full name typed in resolves to that company; "nestle" alone still means Nestlé S.A.
- Class tickers are read in any spelling (`BRK.B`, `brk b`, `BRK-B`), and common decoration is
  stripped (`$AAPL`, `NASDAQ:AAPL`, a trailing comma). The reason line says how the input was read.
- A misspelled legal word no longer blocks the typo list ("microsft corportion" lists Microsoft).
- Work per query is capped (200 characters, 8 words, memoised typo scan), so pasted text cannot
  stall the server: 200 random words took 7.6s, now effectively none. The box also has a length limit.

**Why:** "never guess silently" was the rule, and these were silent guesses. Measured on the real
universe: large and mega-cap tickers typed without their exchange suffix, 20 of 1,371 resolved to
the wrong company, now 0 (268 ask the user to choose, up from 74); full names of mid, large and mega
caps typed in, 11 of 6,354 wrong, now 0. The cost is more "choose one" lists, which is the intended
direction of error. Index memory fell from 105 MB to 88 MB by sharing repeated strings.
**In short:** when two companies could be meant, the tool asks; it no longer picks the smaller one because its name matched.

## D-062 — Visible flags when reported LTM profit looks distorted   (Peer redesign Step 3, 2026-12-14)
**Decision:** LTM EBIT and EBITDA stay "as reported". Two data-quality flags are added; they correct
nothing and exclude nothing, and they appear wherever the other data warnings do (CLI notes, app,
Excel footnotes).
- "Operating income exceeds gross profit in the quarter ending X: a one-off item is likely inside LTM
  EBIT": in any of the four LTM quarters, positive operating income is above positive gross profit by
  at least 2% of that quarter's revenue.
- "LTM EBITDA margin (X%) differs from the provider's summary margin (Y%) by Z points: check for
  one-offs or non-cash items in D&A": the gap is more than 15 points. A provider margin of exactly 0
  counts as missing (the provider writes 0 for banks, brokers and holding companies).

**Why:** operating income is gross profit less operating costs, so it cannot exceed gross profit
unless a gain is booked inside it. Renesas carries about 450bn yen of such a gain in one quarter: its
LTM EBITDA margin shows 64% against about 30% underlying and its EV/EBITDA looks far too low.
Adjusting silently would break the "as reported" rule; saying nothing would mislead. Thresholds were
read off the 476 cached companies: without the 2% floor Lockheed Martin fires on 0.0 to 0.2% of
revenue (the provider's gross-profit line, not a gain); with it 4 companies are flagged (Renesas,
Samsung Biologics, Norfolk Southern, VICI; the last two not checked against filings). For the margin
gap, 18 companies are beyond 10 points and 11 beyond 15; the 10 to 15 band is mostly definitional
(lease depreciation, acquisition amortisation), while the 11 beyond 15 are real reasons to look:
Renesas (the gain), Netflix and Warner Bros. Discovery (content amortisation inside D&A), Marriott
and Hilton (revenue includes cost reimbursements), and others. 15 and 20 points give the same list.
**In short:** the number is not changed; the reader is told when it probably should not be trusted.

## D-063 — Peer screen: one company is one peer, exclusions always win; adaptive size floor tested and left off   (Peer redesign Step 3, 2026-12-14)
**Decision:** four fixes from the pre-merge review, all general rules, plus one experiment.
- **Legal-form variants are one company.** Two lines in the same country whose names differ only by a
  partnership or company form (Inc. against Limited Partnership, L.P., LLC, ULC) are one company; the
  larger line is kept and the other is named in the "Removed duplicate listings" warning. Words that
  can mark a different company (a country, "International", "Trust") are never ignored, so a parent
  and its listed subsidiary (Hyundai Motor and Hyundai Motor India) stay two peers.
- **Another listing of the target is never a peer** (it was the top "peer" of Restaurant Brands).
- **An explicit exclusion beats a curated set**, with a warning naming the peer left out.
- **The target cannot be added as its own manual peer**, with a warning.
- **Adaptive size floor (experiment, off by default).** `PeerConfig.size_min_candidates = N` lowers
  the lower size edge for the largest companies only until N candidates pass, never below the $50bn
  floor of D-055. The default stays 0: the fixed floor of D-055 is unchanged.

**Why:** the same company twice in a peer set double-counts one observation in every median; a peer
the user excluded must not come back through a curated list. On the floor: measured with N = 20 on
the 10 benchmark companies where the floor binds (`benchmark/results/step4/size_floor_measured.md`).
Apple, the case that motivated it, improves (EV/EBITDA gap to the peer median from +0.87 to +0.53 in
log terms; AT&T, Verizon and Adobe leave its top 10), and the three mega caps with a reference set
improve slightly on hit rates (P@10 0.57 to 0.60, R@10 0.42 to 0.44) and on valuation fit. But Tesla's
fit gets worse, the average EV/EBITDA gap over the four companies whose set moves is flat (0.695
against 0.698), and the EBITDA-margin match worsens (13.1 to 16.0 points on the mega caps). Three
companies is not enough to change a default; the switch stays in the code so the question can be
re-opened with a larger sample.
**In short:** duplicates and self-matches are out by rule; the adaptive floor helps Apple and not much else, so it stays off.

## D-064 — The app reloads its own modules when a deploy changes them   (2026-12-14)
**Decision:** at the top of every run `app.py` compares the newest modification time of the project's
Python files with the one this server process saw last (`comps/freshness.py`). If it changed, the
project's loaded modules and the shared caches built from them are dropped, so the imports that
follow read the new files; a browser session started on older code is reset (a link still rebuilds
its view from the query string). If an import still fails because an old module is in memory, the
app reloads once and runs again; a second failure is shown as a real error.

**Why:** the hosting service updates the app by pulling new files into a server that keeps running.
The script is read again from disk, but modules imported earlier stay in memory in their old
version. The deploy of the comparability check hit exactly this: the new `app.py` asked the old
`comps/ui/view.py` for a name it did not have, and the live site showed an ImportError for about
twelve minutes, while every test passed on a clean checkout. The quieter variant is worse: an old
rule keeps running with no error at all. Reproduced locally (old code running without a file
watcher, new files swapped in underneath: same error) and fixed under the same conditions; on the
live site the next deploy came up without a restart. The check costs about forty `stat` calls per
run.
**In short:** new code on disk now means new code in memory, without waiting for someone to restart the server.


## D-065 — Ownership overlap: a peer must be an independent company   (2026-12-14)
**Decision:** the peer screen leaves out, with a line in the funnel that says why, (a) a listed
subsidiary, parent or holding company of the target and (b) a holding company whose business is
another listed company; the operating company is the one that stays. The data provider does not say
who owns whom, so three general signals are used (`comps/peers/ownership.py`), each deliberately strict:

1. **Named parent.** The provider's description says "... is a subsidiary of X" and X is the other company.
2. **Shared name, closely held, other country.** One name sits inside the other ("Unilever" in
   "Hindustan Unilever"), at least 20% of the longer-named company is held by insiders and strategic
   holders (20% is where IAS 28 / ASC 323 presume significant influence), the two are domiciled in
   different countries, and at most 6 companies in the whole universe carry that name.
3. **Same consolidated business.** Both report the same revenue to 1 part in 100,000 in the same
   currency (and EBITDA within 5%); the one worth less (at most 90% of the other) is the holding.

Two additions follow from how holdings appear in practice. A holding that books its stake at equity
shows no shared revenue, so a company the provider names as another's parent and that reports no
revenue of its own (none, or under a tenth of the subsidiary's) is treated as that company's holding.
And a holding can reach the top of a list whose pool does not contain its operating company
(Christian Dior SE in a household-products screen): for each closely held company (insiders at least
50%) that would be shown, up to 5 same-country, same-industry companies are looked up and the
same-revenue test is run. No ticker is named anywhere in the code.

When the multiples are built, a company is also marked as a **holding structure** when minority
shareholders' book equity is at least 30% of its market cap and they took at least 40% of the latest
year's net income; inside one table, the holder of a same-revenue pair is marked too when its
minority interest is at least 10% of its market cap. Its EV multiples are shown with a dagger and left
out of the statistics; P/E still counts. A peer the user adds by hand, or a curated one, is never
removed: it is kept, flagged "not independent of the target", and the comparability check says so.

The comparability check carries an **ownership** finding: links the screen found and the user
overrode, the same rules applied to the table (target against each peer, and peer against peer),
and holding structures. It raises an OK verdict to caution and never to poor.

**Why:** a peer is a second opinion on how the market values a kind of business. A subsidiary is
already inside the target's accounts, so it is the same opinion twice. A holding company is worse for
the arithmetic: the part of the business it does not own enters its enterprise value as minority
interest at BOOK value while its market cap is at market value, which is why such a company shows an
EV/EBITDA of 5-6x next to 12x for the operating company.

**Measured:** on the 32 benchmark companies the top 10 changed for Unilever (Hindustan Unilever and
Christian Dior out), LVMH (Christian Dior out), Honeywell (a company carrying its name and naming it
as parent out) and Porsche AG (Porsche Automobil Holding out). Precision@10 on Unilever went from
0.80 to 0.90; the all-company means moved from 0.396 / 0.351 to 0.404 / 0.354 (`benchmark/results/step5`).

**Limits, stated plainly:** the screen removes a company only on strong evidence. A weaker link is
flagged instead of removed: a two-word shared name that is common in the universe (a Coca-Cola
bottler next to The Coca-Cola Company), or an operating parent and its listed subsidiary both in the
list (Exxon Mobil and Imperial Oil; Deutsche Telekom and T-Mobile US). A parent the provider does
not name is not seen at all: Volkswagen still appears for Porsche AG because the description names an
unlisted intermediate company. The user can untick any of them.
**In short:** subsidiaries, parents and holding companies are out of the automatic list by rule, with the reason shown; what cannot be proven is flagged, not silently kept.

## D-066 — NTM consensus on a different basis from the accounts is flagged and left out   (2026-12-14)
**Decision:** for every company the ratio NTM consensus revenue / LTM reported revenue is compared
with an allowed band of 0.7x to 1.5x, stretched by the company's own latest-quarter year-on-year
growth g: [0.7 x min(1, 1+g), 1.5 x max(1, 1+g)]. Outside the band, the company's EV / NTM multiples
are marked with "§", left out of the statistics and explained in a footnote. P/E NTM stays in. When
the TARGET is flagged, its EV / NTM implied values are NM, with the reason.

**Why:** an NTM revenue of 1.9x LTM for a company whose last quarter was flat is not growth; the
consensus is on another basis (an acquisition or disposal not yet in the accounts, or another revenue
definition). Dividing today's EV by it gives a multiple that looks cheap and means nothing. The
fixed 0.7-1.5x band alone would also flag a chip maker that really is doubling, so the band widens
with reported growth. Only the EV / NTM multiples are excluded because that is where the mismatch
bites: EV reflects today's perimeter and the denominator another one. P/E NTM is price over
consensus EPS, both per share and both on the consensus basis, so it is kept.
**In short:** a forward multiple built on a different perimeter is shown, marked and kept out of the median.

## D-067 — Peer-implied target price: a weighted blend of the implied valuation that already exists   (2026-12-14)
**Decision:** one headline number, the **peer-implied price**, in the target's trading currency, with
a low / mid / high range (peers' 25th percentile, median, 75th percentile) and the upside or downside
against the current price (`comps/calc/target_price.py`). It is a weighted average of the implied
share prices that `implied_valuation` already computes per multiple; nothing is calculated a second
time. Default weights are equal across every multiple that gives a valid price; the user can change
them in the app (the inputs always add up to 100%: changing one rescales the others in proportion),
on the command line (`--weights ev_ebitda_ltm=40,pe_ntm=40,...`) and in the workbook (blue cells on
the Implied Valuation sheet, with the blended price as a live formula).

Left out of the blend, and always listed with the reason: a multiple that is NM for the target or that
the source does not provide; a multiple with fewer than 3 peers in its statistics (the minimum the
comparability check uses); an implied price at or below zero at any of the three points; every
enterprise-value multiple for a bank or insurer (P/E only, as in the comparability check) and for a
target that is itself a holding structure (D-065); a multiple the user set to zero.

**Relation to the "implied price vs market" figure (D-046):** both stay, with different jobs and
different labels. D-046 is the MEDIAN across all multiples of the price at the peer median,
unfiltered. It exists to raise a flag when the peers look wrong, so it is built to be hard to move.
The peer-implied price is a weighted MEAN over a filtered list with visible weights. On a bank they
differ most: the median still counts EV multiples, which mean nothing for a bank (JPMorgan: 384 on
the median, 286 on P/E only). The headline everywhere is the peer-implied price; the median is shown
only next to the comparability check and is called a cross-check. The old headline tile "Implied
price vs market" is gone from the app so that two numbers never compete for the same place.

**Default weights (equal, not tilted to EV/EBITDA and P/E NTM):** measured on the 32 benchmark
companies. A 30/30/10/10/10/10 tilt moves the mid price by a median of 3.3% (more than 10% for 5
companies) and the median distance to the market price is the same (0.35 with either). EV/EBITDA is
the multiple closest to market on its own (a factor of 1.31, against 1.36 for P/E NTM and EV/EBIT and
1.44 for P/E LTM), so the tilt is reasonable, but it does not change the answer enough to justify a
default that hides a judgment. Equal weights are the choice a reader can check in their head.

**Wording:** it is called peer-implied everywhere, never a forecast or a recommendation, and the
line "Educational, not investment advice" stays next to it. When the comparability check says
caution or poor, that warning is printed inside the same card, the CLI block and the workbook.
**In short:** one visible, adjustable blend of numbers the tool already had; the old median stays as the alarm, not the headline.

## D-068 — A peer set that mixes kinds of business is flagged   (2026-12-14)
**Decision:** the comparability check counts a peer as a different kind of business when the provider
puts it in another SECTOR, or in another INDUSTRY with an EBITDA margin at least 15 points away from
the target's. When 30% or more of the classified peers are different, the verdict is at least
caution; below that it is a note. Like the ownership finding, it never makes a verdict poor.

**Why:** a fast-fashion retailer in a luxury set, or a telecom operator in a device maker's set,
passes every number-based test if its multiples happen to sit near the median. Industry alone is not
used because providers split one business across neighbouring labels (household products, personal
care, packaged foods); a different label AND a 15-point margin gap is a different business model.
The 30% line was set on the 32 benchmark sets: it flags 12 (Apple, Microsoft, Tesla, Prologis, LVMH,
Sony, Nintendo, Tencent, SAP, Union Pacific, Berkshire Hathaway, Renesas), all sets where a reader
would ask the same question.

**Effect on the verdict counts:** the automatic sets went from 21 ok / 8 caution / 3 poor to
11 / 17 / 4. That is the intent: an OK now means the numbers agree AND the peers are the same kind
of independent company.
**In short:** numbers that agree are not enough; the peers also have to be the same kind of company.

## D-069 — Multiples the data source cannot provide are hidden, with one line saying so   (2026-12-14)
**Decision:** when a multiple is NM for every company in the table because the source has no such
estimate (EV / NTM EBITDA and EV / NTM EBIT: the provider publishes consensus revenue and EPS only),
the column is not shown in the app, the CLI or the peer statistics, and one note says which
multiples are not shown and why. The Excel workbook keeps its fixed layout, with the note. The rule
looks at the table, not at a list of names: a multiple with a value for any company is shown.
**Why:** a column of NM reads as a defect and hides the columns that carry information.
**In short:** no data, no column, one sentence.

## D-070 — Design pass: one accent, solid surfaces, charts that answer a question   (2026-12-14)
**Decision:** the interface was rebuilt on a small token set (`comps/ui/tokens.py`): a warm, slightly
desaturated dark background, ONE accent colour (no gradient), green and red only for a discount or
premium, amber only for "shown but left out", Inter with tabular figures, an 8px grid, 12px card
radius, 1px borders, motion of 220ms ease-out at most (off under `prefers-reduced-motion`). Every
text pair is tested for WCAG AA contrast.

Choices worth recording:
* **Search in the main area on every screen size**, with live suggestions for the largest ~2,500
  companies and free text for everything else (same lookup as before, D-056). Tests drive it through
  a session-state seam because Streamlit's test harness cannot type free text into a select box.
* **Plotly** (already used by Streamlit, pinned `>=6,<7`) for three charts: EV/EBITDA against margin
  or growth with bubble = market cap (click a peer to leave it out; a chip brings it back), each
  multiple as a strip with the 25th-75th band, and the football field with the blended price on top
  and each multiple's weight. No other new dependency.
* **Tables are hand-built HTML** (sticky header and first column, statistics and target rows set
  apart, amber cells with the reason as a tooltip) because Streamlit's grid cannot do those.
* **Streamlit >= 1.68** is required: its inputs moved to a new component library, and the style
  rules target that markup (a test page lists every rule that matches nothing).
* **Landing preview** is read from a small JSON file written by the daily refresh
  (`--summary-json`), so the first paint shows real numbers without a market-data call.
* **Progress lines** while screening and building come from callbacks in `select_peers` and
  `build_from_tickers`, so the message names the real step.
* The icon files were redrawn in the single accent.
**Why:** the earlier three-colour gradient look was decoration; the brief was a calm, precise product.
**In short:** fewer colours, real numbers on first paint, and charts you can act on.

## D-071 — A data provider that does not answer is not an unknown ticker   (2026-12-14)
**What went wrong:** the data library hides a failed request by default and returns an almost empty
answer. A refusal (rate limit, blocked address, expired session) therefore looked exactly like a
ticker that does not exist, and the app stored "not found" for 24 hours. After a restart of the
hosted app, when the provider refused the new machine, every company searched during the block
showed "no market data available" and would have kept showing it for a day. The server log said
nothing, because the reason was swallowed.

**Decision:**
* The library is told to raise its HTTP errors (`_show_provider_errors`). The switch is process-wide,
  so every other call to the library in this project sits in its own try/except; the FX history
  call returns "no history" on an error, which is what the lookup order (direct pair, inverse pair,
  cross via USD) expects.
* `get_info` keeps three outcomes apart: an answer with a price is cached; **HTTP 404** or an answer
  without any price means the provider says the symbol does not exist, and is remembered under its
  own cache key (`yf:unknown:`); **anything else** (401, 403, 429, 5xx, network) is a refusal:
  nothing is cached, the reason is kept (`failure_reason`) and the next run asks again.
* An empty entry under the old key is ignored and asked again, because old caches cannot tell the
  two cases apart. Cost: each ticker that was truly unknown is asked once more.
* The error for the target says which it is: "the data provider refused the request (HTTP 401
  Invalid Crumb). Nothing is wrong with the ticker and nothing was stored; this is usually
  temporary, so try again in a few minutes." against "no market data available".
* A refusal is written to the server log, at most once a minute per kind, so the cause is visible
  on the host without flooding the log during a screen of hundreds of companies.
* After a refusal, at most once every ten minutes, a **session check** asks Yahoo for a cookie and a
  session token the way the library does and logs one line: the two HTTP status codes, the names of
  the cookies received and the host that answered. "Invalid Crumb" on a summary request only says
  that the session is missing; this line says which step failed. The token is never logged.

**Stricter on purpose:** with errors visible, a company for which one of the provider's two summary
requests fails is now "did not answer" instead of a half-filled record. A half-filled record could
pass the size screen with fields silently missing, which is not a number anyone can defend.
**What the check showed on the hosted app (2026-12-14, 14:17 UTC):** the cookie request succeeds and
the token request is answered with HTTP 429 "Too Many Requests". Yahoo limits token requests per
address, and the host's address is shared with other apps. A server that already holds a token keeps
working (the previous machine did, with one obtained overnight); a freshly started one has to wait
until a token request gets through. The app asks again on every search.
**Limit:** this does not make a blocked server work; it makes the block visible, short-lived in its
effect, and impossible to mistake for missing companies. Live screening on the hosted app depends
on Yahoo accepting the host's address; the daily comps do not (they are built elsewhere).
**In short:** no answer is not the same as "no", and only "no" is remembered.

## D-072 — Missing claims and quote dates (2026-12-15)

Supersedes D-011. Missing debt or cash makes EV and EV-derived prices unavailable. A reported zero remains
a number. P/E implies equity directly, so it remains usable without the EV bridge. Unreported preferred
equity and minority interest stay blank, with their omission disclosed. Reconstruct debt only with both
current and long-term components. A fetch timestamp cannot stand in for a price date.

## D-073 — Reproducible first visit and stale fallback (2026-12-15)

Updates D-057 and D-071. The Ferrari example freezes the 11 December 2026 Yahoo price and FX inputs
from the local cache, the ten automatic peers screened as of 14 December and the seven curated peers.
A common axis isolates the effect of peer choice. A normal search still uses the shared pipeline.
A missing price does not establish a missing symbol. Only a 404 gets a negative cache entry.
Summary timeouts and 502/503/504 responses get one retry. A failed build never substitutes an expired
quote. Offer the last identifiable workbook separately, using the workbook market date instead of the
refresh job date. Earlier archived files keep the methodology in force when generated.

## D-074 — Browser shortcut identity (2026-12-15)

Streamlit serves the existing range mark in the desk palette through stable static URLs. A manifest
supplies 192 and 512 pixel icons, with a separate 180 pixel Apple touch icon. The installed shortcut
opens the root desk, independent of temporary session media URLs. The host browser controls installation.
