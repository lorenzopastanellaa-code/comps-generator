# Global Trading Comps Generator

[![tests](https://github.com/lorenzopastanellaa-code/comps-generator/actions/workflows/tests.yml/badge.svg)](https://github.com/lorenzopastanellaa-code/comps-generator/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue)

Search by company name or ticker (`ferrari`, `LVMH`, `AAPL`, `RACE.MI`, `7203.T`). The tool finds comparable
public companies, pulls their financials, builds Enterprise Value step by step, converts everything to
one currency at one date, computes trading multiples, reads a **peer-implied price range** for the
target and exports a **bank-formatted Excel comps table with live formulas**. It also tells you when
the peers it found may not be a fair benchmark.

Web app (Streamlit) · command line · Excel output · more than 1,300 tests, with every exported workbook
recalculated in tests and checked against the Python engine.

**[Open the valuation desk](https://comps-generator-dcvsxt5ndgczesaapppptt2j.streamlit.app/)** · [See the mobile view](docs/screenshots/desk-webkit-390-luxury.png)

Try Ferrari first. Switch from **Auto-selected** to **Curated luxury** and watch the blended price
move from **€142.16 to €199.99** against the same €380.25 market price. The demo uses recorded
Yahoo Finance data from 11 December 2026 and works even when Yahoo is unavailable.
Select a multiple to compare both prices and see the difference. The guide follows the selected
row as you switch sets. Download the workbook for the active set.
See the [design brief](docs/DESIGN_BRIEF.md) for the interaction and data requirements.

![Ferrari comparison](docs/screenshots/desk-chromium-1440-auto.png)

---

## Coverage and exchange close comparisons

Select **TSMC** or **MORNSUN** in the header, or search [2330.TW](https://comps-generator-dcvsxt5ndgczesaapppptt2j.streamlit.app/?ticker=2330.TW)
or [1240.TWO](https://comps-generator-dcvsxt5ndgczesaapppptt2j.streamlit.app/?ticker=1240.TWO)
to compare Taiwan listings without a market data account. The app joins the latest published
close and ratios by exchange, code and date. It selects peers from the same exchange industry
and lets you exclude companies. The Excel file calculates each implied price as the closing
price multiplied by the peer percentile divided by the company's own ratio. Exchange ratios
are rounded. Negative or missing ratios and peer P/E above 100× are omitted. Each method needs
three eligible peers.

Data from [TWSE](https://openapi.twse.com.tw/) and [TPEx](https://www.tpex.org.tw/openapi/),
under the [Taiwan Open Government Data License 1.0](https://data.gov.tw/license).
This view is limited to closing prices, P/E and P/B. It has no EV bridge or earnings forecasts.
Elsewhere the full valuation depends on Yahoo Finance availability or an existing recorded screen.

When live screening fails without an archive, **Compare model estimates** requests a separate
daily model comparison from [fairvalue-calculator.com](https://www.fairvalue-calculator.com/developers)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The app requests up to 25 listings
and filters by symbol, industry, currency and model date. This source supplies estimates and
assessments. It does not provide closing prices, financial statements or trading multiples.
The model workbook contains only the selected estimates. No market price is inferred.

## What it does

| Stage | What happens | You see |
|---|---|---|
| **Screen peers** | Start from a company name or ticker. A wide candidate pool: companies whose business description is closest to the target's, the same industry, and neighbours of the closest matches, in the target's sector and adjacent sectors. Size band 0.1x–10x of the target's market cap (lower edge never above $50bn), optional region filter. | Ranked candidates with a 0–100 business-model-first score and the reason for each pick |
| **Choose and edit the peer set** | Switch between the automatic list and up to two alternative sets (same industry; similar margins and growth) without a new screen. Untick peers, add your own tickers (scored the same way, marked "manually added"), or choose a hand-picked set where one exists. | The peer set you would defend in a meeting |
| **Build comps** | Fetch financials, build LTM and NTM, convert at one FX date, bridge to EV, compute multiples and statistics. | Multiples, EV build-up, two interactive charts (valuation against margin or growth; each multiple against the peer range), data flags, and one **comparability verdict** (ok, caution or poor) on whether these peers are a fair benchmark |
| **Value** | Turn the peers' 25th percentile, median and 75th percentile multiples into share prices for the target and blend them with visible weights. | The **peer-implied price** with its low / mid / high range and the gap to the current price, a football field showing what each multiple contributes, and the list of multiples used and left out |
| **Export** | One-click Excel download. | Formatted workbook: blue inputs, black formulas, live statistics, the weights as input cells, the verdict and the peer set used |

### Comparing peer sets

![Ferrari with curated luxury peers and a fixed market marker](docs/screenshots/desk-chromium-1440-luxury.png)

<details>
<summary>Mobile screenshots and provider outage example</summary>

<p>
  <img src="docs/screenshots/desk-chromium-375-auto.png" width="30%" alt="Automatic Ferrari peers on mobile">
  <img src="docs/screenshots/desk-webkit-390-luxury.png" width="30%" alt="Curated Ferrari peers on mobile">
  <img src="docs/screenshots/desk-chromium-375-stale.png" width="30%" alt="Simulated provider refusal with a dated Apple workbook">
</p>

The last screenshot simulates a provider refusal. For companies on the [watchlist](watchlist.yaml),
the **Stale snapshot** view lets you edit the recorded peer list, rebuild the valuation, change
weights and download a new Excel file. The original workbook is available under **Data source
and original workbook**. The target price date can differ from the latest peer date.

The recorded screen fixes the eligible companies, reporting currency and FX rates. A SHA-256
check ties the stored inputs to the original workbook. If the inputs are unavailable or fail
that check, only the dated workbook is offered when available. Other companies need live data.
After HTTP 401, 403 or 429 the browser session pauses live screens for two minutes.

</details>

## Example: Ferrari (RACE.MI)

Market data as of 11 Dec 2026 (the "Data date" column of the output); the screen ran on 14 Dec 2026.

Standard classifications put Ferrari with automakers, because there is no "luxury cars" industry.
Ferrari sells about 14,000 cars a year on waiting lists, with luxury-goods margins. The automatic screen
looks at business descriptions and margins, not only the label, and returns a mix of carmakers and
luxury names. Two alternative sets and a hand-picked **luxury peer set** (`peers_overrides.yaml`, with the
rationale written down) are one click away as explicit choices. They give very different answers, which is
why peer selection is the key judgment in comps. Numbers below are from
`python cli.py RACE.MI --peer-set <set> --currency EUR --no-excel`:

| Peer set | Ferrari | Peer 25th pct | Peer median | Peer 75th pct | Peers in stats | Implied price (25th–75th) | Share price | Verdict |
|---|---|---|---|---|---|---|---|---|
| **EV / LTM EBITDA** | | | | | | | | |
| Luxury, curated (Hermès, LVMH, Richemont, Kering, Moncler, Cucinelli; Porsche shown but excluded †) | 23.2x | 8.4x | 12.0x | 15.8x | 6 | €132 – €255 | €380 | ok |
| Auto-selected (Maruti, GM, Hyundai, Prada, Formula One, Moncler, Carnival, LVMH, Toyota, Richemont) | 23.2x | 8.3x | 8.7x | 18.6x | 7 | €131 – €303 | €380 | caution |
| Same industry, closest size (carmakers) | 23.2x | 9.8x | 18.5x | 19.5x | 3 | €156 – €318 | €380 | poor |
| **P / E NTM** | | | | | | | | |
| Luxury, curated | 34.4x | 18.2x | 21.7x | 26.4x | 7 | €201 – €293 | €380 | ok |
| Auto-selected | 34.4x | 10.2x | 14.2x | 20.4x | 10 | €113 – €226 | €380 | caution |
| Same industry, closest size | 34.4x | 5.9x | 6.7x | 8.0x | 10 | €65 – €89 | €380 | poor |

The verdict belongs to the whole peer set, not to a row.

How to read it:
- **The verdict is a prompt to check the peers, not the answer.** On the automatic set it is *caution*:
  Ferrari trades at 2.7x the median of its peers across three multiples, and the peer-implied price is 61%
  below the market. On the carmaker set it is *poor*: the peers' median EBITDA margin is 11% against
  Ferrari's 39%, and the implied price is 72% below the market. The luxury set is *ok*: the gap to the
  market is 49%, just under the 50% threshold.
- **Captive finance.** Several carmakers (GM, Hyundai, Toyota, Ford, Honda, Mercedes-Benz, BMW,
  Volkswagen) have finance arms. Their consolidated EV includes a lending book, so their EV multiples are
  shown with "†" but left out of the statistics (DECISIONS D-047). That is why only 3 carmakers count for
  EV/EBITDA on the carmaker set. P/E is unaffected: 6.7x for those carmakers against Ferrari's 34.4x.
- **The luxury median of 12.0x is the middle of a split set.** Hermès, Richemont and Cucinelli trade at
  15.6–16.8x, the diversified and turnaround names at 8–8.4x. A median hides that split; the 25th and
  75th percentiles next to it show it.

A comps table frames Ferrari's premium; it does not explain it away.

The first screen compares two Ferrari peer sets using recorded Yahoo Finance inputs dated 11 December 2026.
The fixed market marker is €380.25. The equal-weight blend moves from €142.16 to €199.99. Download either
set directly or search to run a new screen. The recorded example is independent of the current data feed.
See the [valuation desk audit](docs/VALUATION_DESK.md) for the terminology and verification strategy.

Command-line output for the default run (trimmed; USD is the default currency):

```text
$ python cli.py RACE.MI --no-excel
TARGET Ferrari N.V. (RACE.MI) | Italy | Consumer Discretionary > Automotive > Automobiles
  market cap $71.8bn | revenue growth (last qtr YoY) 7% | EBITDA margin 34%
...
PEER SET USED: Auto-selected. Companies ranked by one similarity score: business description, classification, EBITDA margin, size and growth.
...
TRADING MULTIPLES  (* = above outlier cap, † = captive finance; both excluded from statistics)
Ticker            Company                       Mkt cap (USDm)  EV (USDm)  EV / LTM EBITDA  P / E NTM
MARUTI.NS         Maruti Suzuki India Limited         46,611.6   45,982.3            20.5x      27.3x
GM                General Motors Company (a)          70,967.8  173,617.8             9.4x†      5.7x
...
Median                                                                                 8.7x      14.2x
RACE.MI (target)  Ferrari N.V.                        71,636.6   73,133.8            23.2x      34.4x
Premium / (discount) to median                                                       167.3%     142.1%
  (a) General Motors Company: captive finance (GM Financial): EV includes the finance arm's debt, so EV multiples are overstated (†); excluded from the statistics.

COMPARABILITY: CAUTION
  The target trades well away from the peer median. This can be a deserved premium or discount, so check the peers before concluding.
  - Median of 3 multiples: 2.7x the peer median (e.g. EV/EBITDA LTM 23.2x vs peer median 8.7x)
  - Peer-implied share price 147.20 vs market price 380.25: 61% below the market
  Check that the peers share the target's business model, margins and growth before relying on the valuation range.
  Other peer sets to try: --peer-set industry  (Same industry, closest size); --peer-set profile  (Similar margins and growth)
```

## Methodology

Every choice is logged with its reasoning in [DECISIONS.md](DECISIONS.md) (more than 60 entries). The key ones:

**Enterprise Value**, built from components, never the provider's EV:

```
EV = Market cap + Total debt (incl. lease liabilities) + Preferred equity + Minority interest − Cash & short-term investments
```
- Market cap = price × shares across **all** share classes (Alphabet and BYD would be understated otherwise).
- Balance sheet = latest **complete** period. Missing debt or cash makes EV unavailable. P/E can still be priced. Unreported preferred equity and minority interest stay blank and are flagged as omitted.
- Leases are in debt by default, so IFRS and US GAAP lessees are comparable. One switch excludes them.

**Financials**
- **LTM** = sum of the last four reported quarters (checked to be consecutive). Otherwise the last fiscal year, flagged.
  If a quarterly column holds year-to-date (cumulative) figures instead of a single quarter, LTM also falls back to the fiscal year, flagged (D-060).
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

**Data-quality flags.** The reported numbers are never adjusted. When something looks off, the tool says so
(CLI notes, the app's "Notes & flags" tab, Excel footnotes) and leaves the figure as reported:
- Operating income above gross profit in one of the four LTM quarters (a one-off gain is likely inside LTM EBIT) (D-062).
- LTM EBITDA margin more than 15 points away from the provider's own summary margin (one-offs or non-cash items in D&A) (D-062).
- LTM replaced by the fiscal year because of year-to-date quarterly columns (D-060), a stale balance sheet, a market cap that covers several share classes, an estimated D&A quarter, debt larger than market cap (possible finance arm).

**Daily snapshots.** Each snapshot is a complete, independent comps run on that day:
- that day's prices and FX rates, and the latest filings and consensus available;
- peers re-screened from scratch.

Comparing two snapshots therefore shows market moves *and* any change in the peer set. The Peer
Selection sheet in each file records which peers were used and why.

### Peer selection: business model first

Industry labels can mislead (Ferrari is filed under "Automobiles"), so candidates are found in two stages:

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
- **One listing per company** (39,842 companies). Depositary receipts and cross-listings on third-country venues are dropped by general venue rules: the home listing or the primary US listing is kept. Share classes of the same company collapse into one row, and so do legal-form variants of one company (Inc. and L.P., for example); another listing of the target itself is never a peer. Preferred-share lines are dropped (D-053, D-063).
- **Exclusions and manual edits.** An explicit exclusion beats a curated set, and the target cannot be added as its own peer (D-063).
- **Market-cap check.** The provider's market cap is reconciled against price × shares. If other share classes explain the gap, the all-class figure is kept and flagged. If the gap is 2x or more and nothing explains it, the company is excluded from scoring, with a visible flag (D-054).
- **Size floor for mega caps.** The lower edge of the size band is never above $50bn. The funnel shows a "size floor applied" note (D-055). An experimental setting that lowers the edge only until a chosen number of candidates pass exists (`PeerConfig.size_min_candidates`); it is off by default (D-063).
- **Name search never guesses silently.** Case, accents and legal suffixes are ignored and small typos are tolerated. When two companies could be meant (`porsche`, `VOW`, `7203`) it lists them and asks (D-056, D-061).

### Alternative peer sets

The automatic list blends five signals. Sometimes you want one view on its own, so the app and the CLI
offer up to two alternatives, cut from the same candidates the screen already scored
(`comps/peers/alternatives.py`, D-059). Switching is instant: nothing is screened or downloaded again.

| Set | Rule | Switch |
|---|---|---|
| **Auto-selected** (default) | The blended 0–100 score above. | `--peer-set auto` (or leave it out) |
| **Same industry, closest size** | Companies in the target's industry, nearest market cap first; the industry group fills in when there are too few. The classic classification-first screen. | `--peer-set industry`, `&set=industry` |
| **Similar margins and growth** | Any sector in the pool, ranked by closeness of EBITDA margin (weight 2) and revenue growth (weight 1), provided the business description is reasonably close. | `--peer-set profile`, `&set=profile` |
| **Hand-picked** (where one exists) | `peers_overrides.yaml`, with the rationale written down. Always an explicit choice, labelled "curated". | `--peer-set curated`, `&set=curated` |

An alternative is offered only if it has at least 5 peers and at least 3 names (or 30% of the list, if
more) that the automatic list does not have. Manual additions stay in every set. Each set carries a
one-sentence description of how it was built, in the app, the CLI and the Excel file. **Neither
alternative beats the automatic list against the benchmark** (see Validation); they are different views,
not better ones.

### Comparability check

After the comps are built, one verdict says whether the peers are a fair benchmark for the target:
**ok**, **caution** or **poor** (`comps/calc/comparability.py`, D-058). It appears as one banner in the app,
a `COMPARABILITY` block in the CLI, and a line on the Comps and Implied Valuation sheets of the Excel file.
It also names the other peer sets you can try.

| Line of evidence | Flagged when |
|---|---|
| EBITDA margin | Target and peer median differ by 15 points or more |
| Revenue growth | Target and peer median differ by 20 points or more |
| Valuation | The median of target multiple ÷ peer median (EV/EBITDA LTM, EV/Revenue LTM, P/E NTM) is 2x or more, or 0.5x or less (3x counts as extreme) |
| Implied price | The median across multiples of the price at the peer median is 50% or more from the market price (the same editable threshold as the Excel warning, D-046); extreme when it is also 3x away. This median is a cross-check, not the headline peer-implied price (see below) |
| Ownership | A peer is not an independent company: a subsidiary, parent or holding company of the target or of another peer, or a holding structure (D-065). Raises ok to caution, never to poor |
| Peer mix | 30% or more of the peers are a different kind of business: another sector, or another industry with an EBITDA margin 15 points or more from the target's (D-068). Raises ok to caution, never to poor |

- **Poor:** a margin or growth gap together with a valuation or implied-price gap, or an extreme valuation-side gap alone. An implied equity value at or below zero is always poor.
- **Caution:** one line of evidence alone, or too little data to judge (fewer than 3 peers, or fewer than 2 lines measurable).
- **Ok:** enough data and nothing flagged. Missing data is never shown as ok.
- **Banks and insurers** are judged on P/E only, because enterprise value means little when deposits and policy liabilities are operating items.

The reason for two kinds of evidence: a valuation premium alone does not prove the peers are wrong
(Ferrari trades at a premium to any set), while a margin or growth gap is direct evidence of a different
business. How often each verdict is given is in the Validation section.

### Peers must be independent companies

A peer is a second opinion on how the market values a kind of business. The screen therefore leaves out,
with the reason in the funnel (`comps/peers/ownership.py`, D-065):

- a **listed subsidiary or parent of the target** (Hindustan Unilever for Unilever): its results are already inside the other's accounts;
- a **holding company whose business is another listed company** (Christian Dior SE and LVMH): both report the same revenue, and the holding's enterprise value counts the part it does not own at book value, so its EV/EBITDA looks half the operating company's. The operating company stays.

The provider does not publish ownership, so the rules use what it does publish: a parent named in the
business description, a shared rare name with 20% or more of the shares closely held in another country,
identical consolidated revenue, or a named parent with no revenue of its own. No ticker is hard-coded.
A company you add by hand is never removed; it is kept, flagged and mentioned by the comparability check.
A company that is itself a holding structure (minority shareholders own a large part of the business)
keeps its P/E but its EV multiples are shown with † and left out of the statistics.

### NTM multiples on a different basis

If a company's NTM consensus revenue is far from its LTM revenue (outside 0.7x–1.5x, widened by the
growth the company actually reported last quarter), the consensus is on another perimeter: an
acquisition or disposal not yet in the accounts, or another revenue definition. Its EV / NTM multiples
are shown with §, left out of the statistics and explained in a footnote; P/E NTM stays (D-066).

### Peer-implied price

One headline number in the target's trading currency (`comps/calc/target_price.py`, D-067):

- each multiple gives a share price at the peers' 25th percentile, median and 75th percentile
  (implied EV − net debt, ÷ shares; or P/E × EPS). This is the implied valuation the tool always had;
- the **peer-implied price** is a weighted average of those prices: low, mid and high. Default weights
  are equal across every multiple that gives a valid price. Change them in the app (they always add up
  to 100%), with `--weights` on the command line, or in the blue cells of the workbook;
- a multiple is left out, and listed with the reason, when it is NM for the target, has fewer than 3
  peers behind it, or implies a price at or below zero. **Banks and insurers use P/E only.**

It is the price at which the target would trade on its peers' multiples. It is not a forecast and not a
recommendation. When the comparability check says caution or poor, that warning is printed next to it.
The comparability check keeps its own, differently built number (the median across all multiples) as a
cross-check; the two are labelled so they cannot be confused.

## Excel output (IB conventions)

- **Comps:** header block (target, data date, currency, units, comparability verdict), merged column groups (Market Data | Financials | EV/Revenue | EV/EBITDA | EV/EBIT | P/E), peers, Max / 75th / Mean / Median / 25th / Min, and the target below in light blue. Gridlines off, frozen panes, landscape print fitted to one page wide, a colour legend and footnotes.
- **Implied Valuation:** target share price at the peer 25th percentile / median / 75th percentile multiples, plus a football-field chart with the current share price as a vertical line. The equity bridge uses named cells (`=(EV-NetDebt)/SharesOut/FX`), a live banner warns when the median implied price is more than 50% (editable) from the market price, and the comparability verdict is shown next to it. Below it, the **peer-implied price** block: one row per multiple with its weight (blue input), whether it is eligible (live formula) and why not, and the blended low / mid / high as `SUMPRODUCT` formulas, so changing a weight changes the price.
- **Company Data:** every hardcoded number in blue, in the company's *original* currency, so any figure can be checked against the annual report; then the FX conversion and EV build-up as formulas.
- **Notes:** sources, definitions, FX rates used and data dates. **Peer Selection:** the screening funnel, score breakdown and the peer sets available.
- **Colour means something:** blue = input, black = formula; target multiples green below / red above the peer median (conditional formatting, so it updates live); growth and margins green / red; amber + `*` = outlier, amber + `†` = captive finance or holding structure and amber + `§` = NTM consensus on a different basis, all excluded from the statistics; `‡` = curated peer; grey italic = NM. The web app uses champagne for the active selection.
- **Levers:** a lease switch, outlier caps, a per-company captive-finance switch and the sanity threshold on the Company Data sheet. Change one and every multiple, statistic, implied price and the chart update.
- **Clean by default:** columns that are NM for every company are hidden (with a note), helper columns are grouped and hidden, and every column is wide enough for its widest value, KRW and IDR included (tested, no `####`).
- **Formatting:** millions to 1 decimal, multiples `0.0x`, "NM", footnotes with sources, definitions and per-company data flags.

## Validation

The peer screen is measured against a benchmark of **32 companies** (`benchmark/reference_peers.yaml`).
For 25 of them the reference is a peer list taken from the company's own filings: 9 competitor lists and
16 pay peer groups. 23 companies were used to tune the score weights; 9 were held out and looked at once.
All runs use one market-data day (14 Dec 2026) and one 24-hour cache, so before and after see the same
prices. Full tables and sources: [`benchmark/results/step4/report.md`](benchmark/results/step4/report.md);
the latest run, with the ownership rules, is in [`benchmark/results/step5/report.md`](benchmark/results/step5/report.md).

**Hit rates** (P@10 = share of our 10 peers that the reference names; R@10 = share of the reference's
reachable peers that we found). Before = the earlier classification-first screen; after = the current
two-stage, business-model-first screen.

| Group | n | P@10 before | P@10 after | R@10 before | R@10 after |
|---|---|---|---|---|---|
| All with a reference | 25 | 0.38 | 0.40 | 0.28 | 0.35 |
| Competitor lists | 9 | 0.39 | 0.49 | 0.45 | 0.61 |
| Pay peer groups | 16 | 0.37 | 0.36 | 0.19 | 0.21 |
| Tuning split | 16 | 0.39 | 0.41 | 0.31 | 0.36 |
| Hold-out split | 9 | 0.35 | 0.39 | 0.23 | 0.34 |

**Valuation fit** (how far the target's multiple sits from the peer median, as a factor): the median gap
is 1.23x before and 1.30x after on EV/EBITDA LTM (all 32 companies), and 1.38x before and 1.36x after on
P/E NTM.

**Comparability verdicts** on the 32 companies, for the automatic set and for the peers a company names
itself (the false-alarm test: a company's own list should rarely be called poor):

| Peer set | n | ok | caution | poor |
|---|---|---|---|---|
| Automatic, numbers only (margin, growth, valuation; Step 3 run) | 32 | 21 | 8 | 3 |
| Automatic, with the ownership and peer-mix findings (current) | 32 | 11 | 17 | 4 |
| Company's own named peers (Step 3 run) | 25 | 12 | 10 | 3 |

The current rule is stricter on purpose: 12 automatic sets mix kinds of business and 5 contain a pair
that is not independent, and an ok now requires that neither is the case (D-065, D-068).

**Alternative sets** (P@10 / R@10 on the tuning and hold-out splits):

| Set | Tuning | Hold-out | Offered for |
|---|---|---|---|
| Automatic | 0.41 / 0.36 | 0.39 / 0.34 | 32 of 32 |
| Same industry, closest size | 0.35 / 0.31 | 0.25 / 0.20 | 28 of 32 |
| Similar margins and growth | 0.31 / 0.30 | 0.26 / 0.19 | 26 of 32 |

**What the numbers show, and what they do not.**
- Recall rose most on competitor lists, the reference type that describes business peers. Precision is roughly flat. The honest summary is "more of the right companies, about the same valuation fit".
- Nine hold-out companies: one company moves a mean by about 0.1, so differences of 0.03 are not evidence on their own.
- Pay peer groups mix business peers with companies competing for the same talent, which caps achievable precision.
- Neither alternative set beats the automatic list against the reference sets. They are offered as different views.
- The verdict thresholds were chosen on the tuning split and the hold-out computed once, so the verdict rates above are a description of behaviour on these companies, not proof that the verdict is right for any other.
- The benchmark is 32 large and mega caps. Small and mid caps are not benchmarked.
- This is one market-data day; fit numbers move with prices.

**Workbook check.** The exported Excel file is recalculated with an independent engine in the tests, and
every EV, multiple and statistic must equal the Python calculation.

**Automated tests**
- More than 1,300 offline tests: synthetic or recorded data, no network.
- They cover the EV bridge, NM and outlier rules, FX (including cross rates and minor units), LTM/NTM construction, peer scoring, alternative sets, the comparability verdict, name search (accents, legal suffixes, typos, ambiguity, ticker passthrough), universe listing rules, market-cap reconciliation, the size floor, the Excel formulas (recalculated and tied to Python, including "change an input → stats update"), the ownership rules, the NTM-basis flag, the peer-implied price and its weights, the charts, the CLI, the design theme (contrast, escaping, motion limits), and the Streamlit app driven headlessly.
- **Regression tests on the benchmark.** `tests/test_regression_benchmark.py` replays recorded inputs for the 32 benchmark companies offline and pins the automatic top 10, the alternative sets offered, the screening verdict and the aggregate hit rates. A change that moves any of them fails the suite. The recorded inputs are in `tests/fixtures/regression/` and are rebuilt on purpose with `scripts/build_regression_fixtures.py`.
- 9 live tests against Yahoo Finance (`pytest -m live`).
- CI runs the offline suite on Python 3.12 and 3.13 on every push.
- The daily refresh is tested offline too: retry, carry-on after a failure, stale-file fallback, 30-day pruning and the workflow definition.

**Runtime** (Apple M1, Python 3.14, market data cached; `scripts/measure_runtime.py`,
[`benchmark/results/step4/runtime.md`](benchmark/results/step4/runtime.md)): a peer screen takes a median
0.28 s, a full comps build 0.46 s, and switching to another peer set 0.75 ms. Process start-up (universe,
vectors, name index) is about 1.2 s once. A cold screen with an empty cache and live provider calls was not
measured locally.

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

For browser checks, use the development environment with Microsoft Playwright Python and its Chromium
and WebKit browsers. Run these commands from the repository root.

```bash
python scripts/desk_browser.py
python -m scripts.check_desk_downloads
pytest -m live tests/test_live.py -k 'fetch_and_convert and (AAPL or RACE or NESN)'
```

The first command launches a loopback-only fixture server, records screenshots and downloads workbooks to
`output/desk-check/`. The second recalculates those downloads. Only the third contacts Yahoo for current
quotes and FX using a fresh temporary cache. For shortcut icons, run Streamlit from the project root so
its static serving configuration and `static/desk.webmanifest` are available.

Run `python scripts/check_hosted_desk.py` against the public site to check the Ferrari switch,
the retained chart selection and the TSMC shortcut. It saves browser captures and downloads to
`output/hosted/`. The TSMC step requires the TWSE service.

Run `python scripts/desk_motion.py` to measure the [Ferrari comparison](docs/MOTION.md) in both browsers.
Set `DESK_RECORD=1` to save a short preview in `output/desk-check/ferrari-motion.webm`.

**Command line** (same engine, same Excel file). `python cli.py --help` lists everything:
```bash
python cli.py RACE.MI                                       # 10 peers, USD, saves ./output/...xlsx
python cli.py RACE.MI --no-excel                            # print the comps and the comparability verdict, write no file
python cli.py ferrari --peers-only                          # a name works too; it prints what it resolved to
python cli.py "louis vuitton" --peers-only                  # resolves to LVMH (MC.PA)
python cli.py unilever --peers-only                         # the ranked candidates and the peer sets available
python cli.py RACE.MI --peer-set industry --no-excel        # same industry, closest size
python cli.py RACE.MI --peer-set profile --no-excel         # similar margins and growth
python cli.py RACE.MI --peer-set curated --no-excel         # the hand-picked luxury set instead of the automatic screen
python cli.py RACE.MI --peers 8 --region Europe --band 0.2 5 --currency EUR --no-excel
python cli.py 7203.T --include 7267.T --exclude F --exclude-leases --no-excel
```

| Flag | Meaning |
|---|---|
| `COMPANY` | Yahoo ticker (`AAPL`, `RACE.MI`) or company name (`ferrari`). An ambiguous name lists the matches and exits with code 3. |
| `--peers N` | Number of peers (default 10) |
| `--region` | `Global` (default), `Europe`, `North America`, `Asia` or `Same country` |
| `--band LOW HIGH` | Market-cap band relative to the target (default 0.1 10) |
| `--currency CCY` | Reporting currency (default USD) |
| `--include` / `--exclude` | Tickers to add or remove (an exclusion also beats a curated set) |
| `--peer-set` | `default` or `auto` (automatic screen), `industry`, `profile`, `curated`. Alternatives are not offered for every company: `--peers-only` lists the sets available. `curated` is an error when the ticker has no hand-picked set. |
| `--exclude-leases` | Leave lease liabilities out of debt |
| `--refresh` | Ignore the 24-hour cache and re-download |
| `--peers-only` | Show the ranked candidates and the peer sets available, then stop |
| `--no-excel` | Print the comps but do not write the Excel file |
| `--out PATH` | Excel path (default `./output/<TICKER>_comps_<date>.xlsx`) |

If one company clearly matches a name, the CLI uses it and prints it. If several plausible companies match (`python cli.py porsche` finds Porsche AG and Porsche SE), it prints the matches and exits with code 3. It never guesses silently.

**Shareable links:** the app's URL always reproduces the current view, e.g.
`?ticker=RACE.MI&peers=8&region=Europe&ccy=EUR&build=1` (add `&set=industry`, `&set=profile` or `&set=curated` to open a different peer set). Links always carry the resolved ticker, even if you typed a name.

<details>
<summary>Module-level tools (for debugging the data)</summary>

```bash
python -m comps.data.fetch AAPL RACE.MI 7203.T       # normalized data, native currency and USD
python -m comps.peers.select RACE.MI --top 15        # funnel + score breakdown
python -m comps.calc.multiples RACE.MI               # step-by-step EV walkthrough
python -m comps.output.excel RACE.MI --peers 7 --include RMS.PA MC.PA
```
</details>

**Measurement scripts** (not needed to use the tool): `scripts/measure_runtime.py` times the screen and the
build, locally or against the live app; `scripts/build_regression_fixtures.py` rebuilds the recorded inputs of
the regression tests; the benchmark itself runs from `comps/peers/benchmark.py`, and its reports are in
`benchmark/results/`.

## Automated jobs

Two GitHub Actions workflows run without you. Details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- **Daily refresh** ([`daily-refresh.yml`](.github/workflows/daily-refresh.yml)): every weekday at 18:30 UTC it rebuilds the comps for each company in [`watchlist.yaml`](watchlist.yaml) and commits the Excel files to `snapshots/` (one folder per day, plus `latest/`). Transient failures get one retry. A failed ticker keeps its last successful snapshot. Locally: `python -m comps.refresh`.
- **Keep-awake** ([`keep-awake.yml`](.github/workflows/keep-awake.yml)): every 4 hours it visits the live app in a headless browser so Streamlit Community Cloud does not put it to sleep ([`scripts/keep_awake.py`](scripts/keep_awake.py)).

## Architecture

```
comps/
├── data/models.py          CompanyData: provider-independent record (the contract between layers)
├── data/fetch.py           yfinance adapter: download → normalize (LTM, NTM, balance sheet, data-quality flags)
├── data/fx.py              FX rates at one date; direct, inverse or cross via USD
├── data/cache.py           SQLite cache: 24h for company data, permanent for historical FX
├── peers/universe.py       ~40k-company global universe, one listing per company
├── peers/search.py         name/ticker lookup on the in-memory universe (no network)
├── peers/select.py         two-stage peer screen + transparent similarity score
├── peers/ownership.py      who is not an independent company: subsidiaries, parents, holding companies
├── peers/alternatives.py   alternative peer sets, cut from the screened candidates (no network)
├── peers/embeddings.py     business-description vectors (built weekly, loaded at run time)
├── peers/benchmark.py      peer-selection benchmark against companies' own peer groups
├── peers/tune.py           score-weight tuning on the benchmark (tuning / hold-out split)
├── calc/multiples.py       EV bridge, multiples, NM/outliers, statistics, implied valuation
├── calc/comparability.py   the ok / caution / poor verdict on whether the peers are a fair benchmark
├── calc/target_price.py    peer-implied price: a weighted blend of the implied valuation, with what was left out
├── output/excel.py         bank-formatted workbook with live formulas
├── ui/view.py              display tables shared by the app and the CLI
├── ui/tokens.py            design tokens: colours, spacing, radius, motion (one accent colour)
├── ui/theme.py             the app's look: CSS and small HTML components built on the tokens
├── ui/charts.py            Plotly charts: valuation scatter, multiples strip, football field
├── pipeline.py             select → fetch → FX → comps → verdict (the single engine behind every front end)
├── freshness.py            reloads the app's modules when a deploy changes the files under a running server
└── refresh.py              daily watchlist refresh: retries, snapshots, latest/ copy, pruning
app.py                      Streamlit UI
cli.py                      command line
assets/                     app icon, favicon and wordmark
.streamlit/config.toml      dark theme colours (kept in sync with ui/tokens.py by a test)
scripts/                    measure_runtime.py, build_regression_fixtures.py, keep_awake.py
benchmark/                  reference peer sets and the measured results (benchmark/results/)
watchlist.yaml              tickers refreshed every weekday
snapshots/                  daily Excel snapshots (written by GitHub Actions)
tests/                      offline unit/integration tests, regression tests (tests/fixtures/regression/), live tests
```

The **data layer is swappable**: everything downstream only sees `CompanyData`. Moving to FactSet,
Capital IQ or Bloomberg means writing one adapter that implements `fetch()` and `screen()`. The
calculations, Excel output and UI stay unchanged.

How the pieces fit together, including how the app switches peer sets without a new screen and where the
comparability verdict is computed and shown: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Known limitations

- **Data source.** yfinance is an unofficial Yahoo Finance wrapper. Data can be incomplete, delayed or rate-limited, especially from shared cloud servers. Some figures are wrong at the source (e.g. Lindt's market cap). These are flagged, not silently fixed.
- **Semi-annual reporters** (many European and Australian companies) fall back to the last fiscal year for LTM, because yfinance has no half-year statements. Flagged as stale.
- **No NTM EBITDA/EBIT consensus** in yfinance, so NTM EV/EBITDA and EV/EBIT cannot be computed. Those columns are hidden with a one-line note instead of showing NM for every company. NTM revenue and P/E are available.
- **Basic shares**, not fully diluted (no option or RSU data for the treasury stock method).
- **Reported, not adjusted** EBIT/EBITDA: one-offs are not normalised. Two flags point at likely distortions (operating income above gross profit; EBITDA margin far from the provider's summary margin) but they do not catch every case.
- **Captive finance** (Toyota, GM, Ford, BMW, Deere, …): yfinance has only consolidated balance sheets, so the industrial-only EV a banker would build is not possible. These companies are listed in `captive_finance.yaml`; their EV multiples are shown with † and excluded from the statistics, P/E still counts. The list is maintained by hand.
- **Two implied-price numbers exist, with different jobs.** The headline peer-implied price is a weighted average over the multiples that are valid for the company (P/E only for banks and insurers). The 50% warning inside the comparability check (D-046) is the median across all multiples, EV multiples included even for a bank; it is labelled a cross-check and the verdict text quotes the P/E-implied price for financial companies (D-058, D-067).
- **The peer-implied price is only as good as the peers.** It says where the target would trade on its peers' multiples; it does not say the target should trade there. Ferrari's is 63% below its market price on a set of carmakers and luxury groups, which describes the peer set, not Ferrari.
- **Ownership is inferred, not known.** The provider does not publish who owns whom. The rules catch what its data shows (a named parent, a shared rare name with a closely held company, identical revenue). A parent it does not name is missed: Volkswagen still appears for Porsche AG. An operating parent and its listed subsidiary in the same list (Exxon Mobil and Imperial Oil) are flagged by the comparability check, not removed.
- **Peer selection is a judgment.** Business descriptions help where labels mislead, but they are short, generic text: Ferrari's description is still closest to other carmakers', and a conglomerate (Berkshire, Siemens) has no natural peer set. On the benchmark the automatic screen finds about a third of the peers that companies name themselves (recall@10 0.35). Hand-picked sets (`peers_overrides.yaml`) and manual edits exist for these calls, always labelled.
- **The alternative sets do not beat the automatic list** against the benchmark's reference sets. They are different views to cross-check the result, not better peers.
- **The benchmark is 32 large and mega caps.** Small and mid caps are not benchmarked, the comparability thresholds were calibrated on the same companies, and one company is worth about 11 points of any hold-out rate.
- **Cold runtime is not measured locally.** The timings above use a warm cache. A screen with an empty cache makes up to 150 live provider calls; how long that takes depends on the provider and was not measured on a local machine.
- **Mega caps and the size floor.** The lower edge of the size band is never above $50bn, so the largest companies still get a peer pool (Microsoft: 56 candidates in the band instead of 6). The trade-off: a mega cap's peers are then much smaller companies. Apple's set includes Intel, AT&T, Cisco and Verizon. The funnel shows a "size floor applied" note.
- **Live suggestions cover the largest ~2,500 companies.** Any other listed company is found by typing its name or ticker and pressing Enter; the matches are then listed.
- **Multi-class companies.** Market cap uses all share classes, but the unlisted classes are valued at the listed line's price.
- **financedatabase is a static snapshot.** Stale tickers are cleaned by the live market-data check, but very recent IPOs may be missing.

---

*MIT licensed. Educational, not investment advice. Market data © its respective providers, retrieved via
yfinance. The workbooks in `snapshots/` and attached to releases contain figures derived from that data,
for illustration only.*
