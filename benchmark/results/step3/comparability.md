# Comparability check: rule, thresholds and benchmark calibration

Engine: `comps/calc/comparability.py` (`assess_comps`, `assess_screen`). Data: the 32 benchmark companies of `benchmark/reference_peers.yaml`, market data of 14 Dec 2026 (the cache the Step 2 results used). Each company is checked on (a) the automatic top-10 peer set and (b) the peer set the company names itself (25 companies have one; 9 industry-type references, 16 pay-peer-group references). Machine-readable copy: `comparability.json`.

## The rule

Two kinds of evidence, weighted differently.

* **Fundamentals gap** (EBITDA margin, revenue growth): direct evidence that the peers are a different kind of business.
* **Valuation gap** (target multiple vs peer median on EV/EBITDA LTM, EV/Revenue LTM, P/E NTM; plus the D-046 implied-price gap): only indirect evidence. A company can deserve a premium to its true peers, and companies often trade far from the peers they name themselves.

| Level | When |
|---|---|
| **poor** | a fundamentals gap AND a valuation gap (two independent lines of evidence agree); or an extreme valuation gap alone (3x the peer median or more, where no premium is plausible) |
| **caution** | exactly one line: a fundamentals gap alone, or a valuation gap alone ("may be a deserved premium"); or too little data to judge (said explicitly) |
| **ok** | nothing flagged and enough data to have looked (at least 2 of the 3 lines measurable; at least 3 peers) |

Missing data: a metric that cannot be measured (NM multiple, bank without EBITDA, no NTM estimate, fewer than 3 peers behind a median) is left out of the findings and listed under `unmeasured`; it is never counted as ok.
The valuation gap is the **median** log ratio across the measurable headline multiples (the same robustness idea as D-046: one odd multiple cannot drive it). The implied-price gap (D-046) is folded in as a second valuation-side finding. It is flagged exactly when the existing check is: |median implied price / market price - 1| > `result.config.sanity_threshold` (50% by default, the editable Excel cell), so the app banner and the Excel live banner cannot disagree. It is marked extreme (poor on its own, like an extreme multiple gap) only when it is also at least 3x away from the market price in either direction (implied +200% or -67%), which D-046 flags too.

For `assess_screen` (no valuation exists yet): one flagged gap = caution, margin AND growth both flagged = poor. Growth there is last-quarter year-on-year; in `assess_comps` it is NTM consensus revenue / LTM revenue - 1.

## Thresholds (chosen on the tune split only)

| Setting | Value | Why |
|---|---|---|
| EBITDA margin gap | 15 points | peers inside one industry routinely differ by ~10 points; 15 is beyond normal dispersion (the screen scores a candidate at zero at 20) |
| Revenue growth gap | 20 points | the screen's zero-score tolerance; growth is noisy (spin-offs, acquisitions), so wider than margin |
| Valuation ratio (flag) | 2.0x / 0.5x | twice or half the peer median: beyond what a deserved premium usually explains; matches the benchmark's own "off by 2x" line |
| Valuation ratio (extreme) | 3.0x | three times the median: the peers, not a premium, are the likelier explanation |
| Minimum observations behind a median | 3 | a median of two is not a benchmark |
| Minimum peers in the set | 3 | same |

Selection: a 27-point grid (margin 10/15/20 x growth 15/20/30 x valuation ratio 1.5/2.0/2.5, extreme 3.0 vs 4.0) was scored on the **tune split** (23 companies on the automatic set, 16 on their own reference sets). Extreme 3.0 vs 4.0 made no difference; 1.5x flagged 7-9 of 23 automatic sets (too noisy); margin 10 turned Ferrari's own named set (and its automatic set) into "poor" on a 10-point margin gap that a luxury-goods premium explains. 15 / 20 / 2.0 / 3.0 gives 1 poor and 5 caution on the automatic tune sets and 2 poor on the tune reference sets, and sits on a plateau (neighbouring points move by one company). The full tune grid is in `comparability.json` (`tune_grid`). The hold-out numbers below were computed once with these values; nothing was tuned on them.
Disclosure: the hold-out rows were visible in my first exploratory printout (before the grid). A later rule change (implied price flagged exactly like D-046, not on a symmetric log scale) was made for consistency with the Excel banner, not by looking at results; it moves MC.PA (tune) from ok to caution and NOVO-B.CO (hold-out) from caution to poor relative to a symmetric-log variant I had briefly used.

## Firing rates, finished comps (`assess_comps`)

### Automatic peer sets

| Group | n | ok | caution | poor |
|---|---|---|---|---|
| Tune split | 23 | 17 (74%) | 5 (22%) | 1 (4%) |
| Hold-out split | 9 | 4 (44%) | 3 (33%) | 2 (22%) |
| All | 32 | 21 (66%) | 8 (25%) | 3 (9%) |
| Industry-type reference sets | 9 | 6 (67%) | 2 (22%) | 1 (11%) |
| Pay-peer-group reference sets | 16 | 11 (69%) | 4 (25%) | 1 (6%) |

### Companies' own reference sets (false-alarm proxy)

| Group | n | ok | caution | poor |
|---|---|---|---|---|
| Tune split | 16 | 9 (56%) | 5 (31%) | 2 (12%) |
| Hold-out split | 9 | 3 (33%) | 5 (56%) | 1 (11%) |
| All | 25 | 12 (48%) | 10 (40%) | 3 (12%) |
| Industry-type reference sets | 9 | 6 (67%) | 3 (33%) | 0 (0%) |
| Pay-peer-group reference sets | 16 | 6 (38%) | 7 (44%) | 3 (19%) |

A set the company names itself should rarely be called poor: 3 of 25 (12%), none of the 9 industry-type references, and 1 of 9 on the hold-out. Caution is common on reference sets (10 of 25): pay peer groups mix sizes and business lines, and several named sets sit far from the target on valuation (Ferrari, Apple, Adobe) without being wrong. The 3 poor reference sets are Visa and Prologis (pay groups with a 27-29 point margin gap and a 2.3-2.4x valuation gap: a genuine mismatch in the benchmark's weakest reference type) and Renesas (see the data note below).

## Firing rates, screening only (`assess_screen`)

### Automatic peer sets

| Group | n | ok | caution | poor |
|---|---|---|---|---|
| Tune split | 23 | 22 (96%) | 1 (4%) | 0 (0%) |
| Hold-out split | 9 | 6 (67%) | 3 (33%) | 0 (0%) |
| All | 32 | 28 (88%) | 4 (12%) | 0 (0%) |
| Industry-type reference sets | 9 | 8 (89%) | 1 (11%) | 0 (0%) |
| Pay-peer-group reference sets | 16 | 14 (88%) | 2 (12%) | 0 (0%) |

### Reference sets

| Group | n | ok | caution | poor |
|---|---|---|---|---|
| Tune split | 16 | 12 (75%) | 4 (25%) | 0 (0%) |
| Hold-out split | 9 | 6 (67%) | 2 (22%) | 1 (11%) |
| All | 25 | 18 (72%) | 6 (24%) | 1 (4%) |
| Industry-type reference sets | 9 | 8 (89%) | 1 (11%) | 0 (0%) |
| Pay-peer-group reference sets | 16 | 10 (62%) | 5 (31%) | 1 (6%) |

The automatic set is built to match margin and growth, so gaps are small by construction; the screen-only check mostly guards alternative sets (e.g. a wider sector set). It cannot see valuation, so it labels fewer sets than the full check.

## Per company

Level on the automatic set / on the reference set; `scr` = the screening-only level. Driver = the worst finding.

| Ticker | Split | Ref type | Auto set | scr | Auto driver | Ref set | scr | Ref driver |
|---|---|---|---|---|---|---|---|---|
| AAPL | holdout | pay | caution | ok | Median of 3 multiples: 2.0x the peer median (e.g. EV/Revenue LTM 10.3x vs peer median 5.2x) | caution | ok | Peer-implied share price 167.00 vs market price 338.65: 51% below the market |
| NVDA | holdout | pay | ok | caution | - | caution | poor | EBITDA margin 66% vs peer median 38%: 29 points higher |
| MSFT | holdout | pay | caution | caution | EBITDA margin 59% vs peer median 38%: 21 points higher | caution | caution | EBITDA margin 59% vs peer median 36%: 23 points higher |
| ADBE | holdout | pay | ok | ok | - | caution | ok | Median of 3 multiples: 0.5x the peer median (a discount) (e.g. EV/EBITDA LTM 8.2x vs peer median 17.2x) |
| V | tune | pay | caution | ok | Median of 3 multiples: 2.8x the peer median (e.g. P/E NTM 27.8x vs peer median 10.0x) | poor | caution | Median of 3 multiples: 2.3x the peer median (e.g. P/E NTM 27.8x vs peer median 11.8x) |
| JPM | holdout | industry | ok | ok | - | ok | ok | - |
| PLD | tune | pay | ok | ok | - | poor | caution | Median of 3 multiples: 2.4x the peer median (e.g. P/E NTM 34.6x vs peer median 14.5x) |
| KO | tune | pay | ok | ok | - | ok | ok | - |
| TSLA | tune | none | poor | ok | Median of 3 multiples: 7.7x the peer median (e.g. EV/Revenue LTM 13.1x vs peer median 1.7x) | n/a | n/a | - |
| BRK-B | tune | none | ok | ok | - | n/a | n/a | - |
| NKE | tune | pay | ok | ok | - | ok | ok | - |
| CAT | tune | pay | ok | ok | - | ok | ok | - |
| XOM | tune | industry | ok | ok | - | ok | ok | - |
| HON | tune | pay | caution | ok | Revenue growth -33% vs peer median 8%: 41 points lower | caution | ok | Revenue growth -33% vs peer median 8%: 41 points lower |
| UNP | tune | pay | ok | ok | - | caution | caution | EBITDA margin 50% vs peer median 28%: 21 points higher |
| JNJ | tune | industry | ok | ok | - | ok | ok | - |
| RACE.MI | tune | industry | caution | ok | Median of 3 multiples: 2.7x the peer median (e.g. EV/EBITDA LTM 23.2x vs peer median 8.7x) | caution | ok | Median of 3 multiples: 2.8x the peer median (e.g. EV/EBITDA LTM 23.2x vs peer median 8.4x) |
| P911.DE | tune | pay | ok | ok | - | ok | ok | - |
| MC.PA | tune | none | caution | ok | Peer-implied share price 598.91 vs market price 388.00: 54% above the market | n/a | n/a | - |
| NESN.SW | holdout | pay | ok | ok | - | ok | ok | - |
| ULVR.L | tune | industry | ok | ok | - | ok | ok | - |
| ASML.AS | tune | pay | ok | ok | - | caution | caution | Revenue growth 44% vs peer median 17%: 27 points higher |
| SAP.DE | tune | pay | ok | ok | - | ok | ok | - |
| SIE.DE | tune | none | caution | ok | Revenue growth -18% vs peer median 18%: 35 points lower | n/a | n/a | - |
| NOVO-B.CO | holdout | industry | poor | caution | Peer-implied share price 431.29 vs market price 286.55: 51% above the market | caution | caution | EBITDA margin 50% vs peer median 34%: 16 points higher |
| SHEL.L | tune | industry | ok | ok | - | ok | ok | - |
| BHP.AX | tune | industry | ok | ok | - | caution | ok | EBITDA margin 54% vs peer median 38%: 16 points higher |
| CBA.AX | holdout | industry | caution | ok | Peer-implied share price 66.14 vs market price 167.19: 60% below the market | ok | ok | - |
| 7974.T | tune | none | ok | caution | - | n/a | n/a | - |
| 6758.T | tune | none | ok | ok | - | n/a | n/a | - |
| 0700.HK | tune | none | ok | ok | - | n/a | n/a | - |
| 6723.T | holdout | pay | poor | ok | Peer-implied share price 6,290.44 vs market price 2,639.00: 138% above the market | poor | ok | Peer-implied share price 8,184.15 vs market price 2,639.00: 210% above the market |

## Worked examples

### 1. Extreme valuation gap with ordinary fundamentals: poor

**TSLA, automatic set, level: poor.** The peers look like a poor fit: the target trades at a very different multiple from them.

* [poor] Median of 3 multiples: 7.7x the peer median (e.g. EV/Revenue LTM 13.1x vs peer median 1.7x)
* [poor] Peer-implied share price 40.27 vs market price 349.17: 88% below the market
* [ok] EBITDA margin 10% vs peer median 11%: 1 point lower
* [ok] Revenue growth 17% vs peer median 10%: 7 points higher

Margins and growth match the automotive peers, yet the company trades at 7.7x their EV/Revenue. With the fundamentals in line, this is not a peer-set error in the ordinary sense: the market prices something the peers do not have. It is still "poor" because no peer median at one-eighth of the price can anchor a valuation, and the banner tells the user to look at the peers before relying on the range.

### 2. A premium that may be deserved: only caution

**RACE.MI, automatic set, level: caution.** The target trades well away from the peer median. This can be a deserved premium or discount, so check the peers before concluding.

* [caution] Median of 3 multiples: 2.7x the peer median (e.g. EV/EBITDA LTM 23.2x vs peer median 8.7x)
* [caution] Peer-implied share price 147.20 vs market price 380.25: 61% below the market
* [ok] EBITDA margin 39% vs peer median 25%: 14 points higher
* [ok] Revenue growth 10% vs peer median 7%: 4 points higher

Ferrari trades at 2.7x the median of automakers while its margin gap (14 points, just under the 15-point flag) and growth gap are small. Valuation alone, however large, is not proof that the peers are wrong: a luxury franchise can deserve a premium. The banner says so and asks the user to check; it does not call the set poor. Its own named set (also a premium of 2.8x) gets the same verdict.

### 3. Fundamentals and valuation agree: poor on a named set

**V, own reference set, level: poor.** The peers look like a poor fit: they differ from the target in profitability or growth and the target trades far from them.

* [caution] Median of 3 multiples: 2.3x the peer median (e.g. P/E NTM 27.8x vs peer median 11.8x)
* [caution] Peer-implied share price 178.93 vs market price 429.40: 58% below the market
* [caution] EBITDA margin 68% vs peer median 39%: 29 points higher
* [ok] Revenue growth 14% vs peer median 14%: 0 points higher

Visa's own pay-peer group includes lower-margin companies. A 29-point margin gap and a 2.3x valuation gap together are two independent signs that these peers are a different kind of business, which is exactly what the rule is for.

### 4. A fundamentals flag that is probably noise: caution

**HON, automatic set, level: caution.** The peers differ from the target in profitability or growth.

* [ok] Median of 3 multiples: 0.7x the peer median (a discount) (e.g. EV/EBITDA LTM 14.1x vs peer median 19.4x)
* [ok] Peer-implied share price 341.28 vs market price 227.76: 50% above the market
* [ok] EBITDA margin 19% vs peer median 23%: 4 points lower
* [caution] Revenue growth -33% vs peer median 8%: 41 points lower

Valuation and margin are in line. The growth gap is -33% (consensus NTM revenue below LTM, consistent with a portfolio separation) vs peers' +8%: growth measured this way reflects the perimeter change, not the quality of the peers, which is why a growth gap alone is only caution.

## Which automatic sets are poor or caution

| Level | Companies |
|---|---|
| poor | TSLA (Median of 3 multiples: 7.7x the peer median (e.g. EV/Revenue LTM 13.1x vs peer median 1.7x)); NOVO-B.CO (Peer-implied share price 431.29 vs market price 286.55: 51% above the market); 6723.T (Peer-implied share price 6,290.44 vs market price 2,639.00: 138% above the market) |
| caution | AAPL (Median of 3 multiples: 2.0x the peer median (e.g. EV/Revenue LTM 10.3x vs peer median 5.2x)); MSFT (EBITDA margin 59% vs peer median 38%: 21 points higher); V (Median of 3 multiples: 2.8x the peer median (e.g. P/E NTM 27.8x vs peer median 10.0x)); HON (Revenue growth -33% vs peer median 8%: 41 points lower); RACE.MI (Median of 3 multiples: 2.7x the peer median (e.g. EV/EBITDA LTM 23.2x vs peer median 8.7x)); MC.PA (Peer-implied share price 598.91 vs market price 388.00: 54% above the market); SIE.DE (Revenue growth -18% vs peer median 18%: 35 points lower); CBA.AX (Peer-implied share price 66.14 vs market price 167.19: 60% below the market) |

## Caveats

* 6723.T (Renesas): the comps table computes an LTM EBITDA margin of 64% (EBIT 52% of revenue) against 30% in the provider's screening summary. The check fires on the 34-point gap, but the gap looks like a data problem in the comps build (or a one-off in LTM EBIT), not a peer-set problem. Not touched here (outside this piece).
* The implied-price gap uses all eight multiples (D-046) and its asymmetric percent threshold (+50% is only a 1.5x gap, -50% a 2x gap), the valuation finding only the three headline ones with 2x / 3x; the two can disagree. Both sit on the valuation side of the rule and never count twice.
* 25 of 32 companies have a reference set and 9 of those are in the hold-out: rates are indicative, one company is 4 percentage points of the hold-out.
