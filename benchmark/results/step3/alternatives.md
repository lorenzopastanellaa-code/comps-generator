# Step 3: alternative peer sets

Run on 14 Dec 2026, 32 benchmark companies, lists of n = 10, from the candidates the screen already scored (no new market-data calls for the peer sets). P@10 = share of the 10 peers that the reference set names; R@10 = share of the reference's reachable peers found. 25 companies have a reference set (16 tune, 9 hold-out); precision is divided by the peers actually returned.

## The rules

| Key | Label | How the set is built |
|---|---|---|
| auto | Automatic (similarity score) | One blended score: business description 42, classification 11, EBITDA margin 21, size 21, growth 5 (D-052). |
| industry | Same industry, closest size | Companies in the target's industry, nearest market cap first (log distance); if fewer than n, companies of the same industry group fill the list, again nearest first. Companies in a wider sector are not used. |
| profile | Similar margins and growth | Any sector in the pool. Rank = closeness of EBITDA margin (weight 2) and revenue growth (weight 1) to the target's, each falling to 0 at a 20-point gap, rounded to whole percent; ties go to the closer business description. A company must have a description at least 25% of the way from the typical in-scope company to the target's nearest neighbour, so a software firm is never a peer of a car maker just because the margins match. Missing growth counts as no closeness; missing margin excludes the company. Not available when the target has no EBITDA margin (e.g. banks). |
| business | Closest business description | Description similarity only (not shipped by default; `max_sets=3`). |

Gates: an alternative is offered only with at least 5 peers and at least max(3, 30% of n) names that are not in the automatic list (3 of 10). 5 is the least from which a median is still meaningful; 3 of 10 means at least a third of the displayed names are new, so the button is worth clicking. Manual inclusions stay in every set (they take part of the n places); excluded tickers are never candidates. Industry and profile sets that are identical are listed once.

## Precision and recall against the reference sets

The profile floor (0.25) and margin weight (2) were chosen on the TUNE split only (grid: margin weight 1, 2, 3, 6 x floor none, 0, 0.25, 0.5; floor 0.5 raised tune precision to 0.37 but cut availability from 81% to 66% and worsened the margin fit, so it was not taken; differences between neighbouring points are less than one company). Hold-out is reported unchanged. Industry and business have no tunable parameter.

| Set | Tune P@10 | Tune R@10 | Hold-out P@10 | Hold-out R@10 | All P@10 | All R@10 |
|---|---|---|---|---|---|---|
| Automatic | 0.41 | 0.36 | 0.38 | 0.34 | 0.40 | 0.35 |
| Same industry, closest size | 0.35 | 0.31 | 0.25 | 0.20 | 0.31 | 0.27 |
| Similar margins and growth | 0.31 | 0.30 | 0.26 | 0.19 | 0.30 | 0.26 |
| Closest business description | 0.31 | 0.26 | 0.27 | 0.27 | 0.30 | 0.26 |

n: tune 16, hold-out 9 (profile: hold-out 7, because JPM and CBA.AX have no EBITDA margin and no profile set). Where a rule is not usable the company is still scored with its (short or empty) set. On the companies where each rule IS usable, the automatic set scores (all splits) P 0.39 / R 0.35 against industry 0.28 / 0.25, and 0.41 / 0.34 against profile 0.29 / 0.27.

Reading: no alternative beats the automatic list against the reference sets, as expected (the reference sets name business competitors, which is what the automatic score is tuned for). The alternatives are offered as different views, not better ones. With 9 hold-out companies, differences of 0.05 are within noise (a single company can move a mean by up to about 0.1).

## How often a set is usable, and how different it is

| Rule | Usable (of 32) | Mean new names vs automatic (of 10) | Mean overlap with automatic | Mean set size |
|---|---|---|---|---|
| industry | 28 (88%) | 5.0 | 4.8 | 9.8 |
| profile | 26 (81%) | 3.8 | 5.5 | 9.4 |
| business | 31 (97%) | 4.4 | 5.6 | 10.0 |

With the two shipped rules: both offered for 23 companies, one for 8, none for 1. When both are offered they share 2.7 names on average (of 10), so they are different views of each other too.

Not usable, industry: PLD (10 peers, 2 new), TSLA (5 peers, 1 new), ULVR.L (10 peers, 2 new), NOVO-B.CO (10 peers, 2 new).
Not usable, profile: NVDA (10 peers, 2 new), JPM (0 peers, 0 new), TSLA (10 peers, 2 new), BRK-B (10 peers, 2 new), UNP (10 peers, 2 new), CBA.AX (0 peers, 0 new) (JPM, CBA.AX: no EBITDA margin for banks).

## Fit proxies from screening data

Median over the 32 companies of the median absolute gap between the target and the peers in the set (percentage points).

| Set | EBITDA-margin gap | Revenue-growth gap |
|---|---|---|
| auto | 4.0 | 5.8 |
| industry | 8.2 | 8.1 |
| profile | 3.2 | 4.5 |
| business | 11.5 | 7.5 |

The profile set is closer than the automatic set by construction; the industry set is about twice as far in margin; the business set is the furthest (it ignores the financial profile entirely).

## Valuation fit on five illustrative companies

Full comps for each set, built with `build_from_tickers` (the local market-data cache covered all downloads; no rate limit was hit). lr = ln(target multiple / peer median): 0 is a perfect fit, 0.69 is a factor of two. A set that is missing for a company was not usable for it (TSLA: only the business set qualified). This is five companies, not evidence of a ranking.

| Company | Set | EV/EBITDA lr | EV/Revenue lr | P/E NTM lr |
|---|---|---|---|---|
| RACE.MI | auto | +0.98 | +1.22 | +0.88 |
| RACE.MI | industry | +0.23 | +1.47 | +1.63 |
| RACE.MI | profile | +0.98 | +1.13 | +0.77 |
| RACE.MI | business | +0.79 | +1.36 | +1.04 |
| TSLA | auto | +1.81 | +2.04 | +2.49 |
| TSLA | business | +1.81 | +1.24 | +2.44 |
| AAPL | auto | +0.87 | +0.69 | +0.63 |
| AAPL | industry | +0.47 | +0.37 | +1.25 |
| AAPL | profile | +1.25 | +1.15 | +0.91 |
| AAPL | business | +0.60 | +0.56 | +0.63 |
| V | auto | +0.27 | +1.84 | +1.02 |
| V | industry | +0.27 | +0.89 | +0.67 |
| V | profile | +0.45 | +1.25 | +0.27 |
| V | business | +0.43 | +1.93 | +0.71 |
| NKE | auto | -0.02 | -0.50 | +0.47 |
| NKE | industry | +0.12 | -0.70 | +0.34 |
| NKE | profile | +0.10 | -0.18 | +0.63 |
| NKE | business | +0.21 | -0.32 | +0.67 |

Mean absolute lr over all company-multiple pairs shown: auto 1.05 (n=15), industry 0.70 (n=12), profile 0.76 (n=12), business 0.98 (n=15). The sets are close on this small sample (no rule is reliably better); the industry set is best on RACE.MI EV/EBITDA, AAPL and V, the profile set on RACE.MI P/E and V P/E.

## What the sets look like (top 10)

### RACE.MI

| Set | Tickers |
|---|---|
| Automatic (similarity score) | MARUTI.NS, GM, 005380.KS, 1913.HK, FWONA, MONC.MI, CCL, MC.PA, 7203.T, CFR.SW |
| Same industry, closest size | GM, 005380.KS, MARUTI.NS, F, 7267.T, MBG.DE, BMW.DE, VOW.DE, BAJAJ-AUTO.NS, 000270.KS |
| Similar margins and growth | ADP.PA, MONC.MI, CCL, 2020.HK, 1913.HK, CFR.SW, 002602.SZ, FWONA, MC.PA, PM |
| Closest business description | MARUTI.NS, 1913.HK, PIRC.MI, FWONA, GM, MONC.MI, 005380.KS, 7203.T, RNO.PA, CCH.L |

### TSLA

| Set | Tickers |
|---|---|
| Automatic (similarity score) | 7203.T, GM, 005380.KS, 1211.HK, CAT, 0300.HK, CVNA, PWR, AIR.DE, UPS |
| Closest business description | 1211.HK, GM, 7203.T, 005380.KS, CAT, 373220.KS, EMR, 3750.HK, ABBN.SW, PH |

Not offered: industry, profile.

### ULVR.L

| Set | Tickers |
|---|---|
| Automatic (similarity score) | HINDUNILVR.NS, CL, KMB, PG, RKT.L, OR.PA, NESN.SW, HEN.DE, CDI.PA, CHD |
| Similar margins and growth | KMB, CHD, OR.PA, CL, NESN.SW, GIS, HLN.L, CDI.PA, BN.PA, BAYN.DE |
| Closest business description | HINDUNILVR.NS, PG, RKT.L, CL, NESN.SW, KMB, KRZ.IR, BEI.DE, 4452.T, ESSITY-A.ST |

Not offered: industry.

### AAPL

| Set | Tickers |
|---|---|
| Automatic (similarity score) | GOOG, INTC, T, AMD, BRK-A, CSCO, MSFT, NFLX, ADBE, VZ |
| Same industry, closest size | DELL, STX, WDC, SNDK, 1810.HK, CSCO, ANET, MSI, HPE |
| Similar margins and growth | ADBE, T, INTU, NFLX, TMUS, BRK-A, EMR, VZ, MSI, INTC |
| Closest business description | INTC, GOOG, 1810.HK, AXP, AMD, T, ARM, SHOP.TO, BAC, MSFT |

### NKE

| Set | Tickers |
|---|---|
| Automatic (similarity score) | ADS.DE, 2020.HK, RL, VFC, AS, LEVI, HM-B.ST, TITAN.NS, 7936.T, 000333.SZ |
| Same industry, closest size | TITAN.NS, CDI.PA, ADS.DE, 2020.HK, HM-B.ST, TPR, RL, KER.PA, 7936.T, AS |
| Similar margins and growth | 000333.SZ, VFC, HM-B.ST, ORK.OL, GAP, POOL, SKY, OSK, 7203.T, ADS.DE |
| Closest business description | ADS.DE, 2020.HK, 7936.T, DECK, LEVI, LULU.NE, VFC, AS, RL, FRAS.L |

## Decision: which two ship

* **Industry, closest size** and **Similar margins and growth** ship. Each adds information the automatic score blends away: the first is the screen a banker would recognise (classification then size), the second is the financial profile. They share only about 3 of 10 names, they are available for 28 and 26 of 32 companies, and the profile set has the smallest margin and growth gaps of any set (3.2 and 4.5 points).
* **Closest business description** is dropped by default (kept behind `max_sets=3`). The description is already the largest weight of the automatic score, so the set contains no signal the automatic list does not use; its margin gap (11.5 points) is the worst of all sets; and it does not beat the others on the valuation proxies in the five-company check. Its hold-out precision is the best of the three alternatives (0.27 against 0.25 and 0.26) but that is a difference of less than one company in 9.
* None of the alternatives is a replacement for the automatic list: it is better against the reference sets on every split.
