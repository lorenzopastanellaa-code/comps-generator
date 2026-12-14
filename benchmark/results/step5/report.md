# Benchmark after the ownership, NTM-basis and peer-mix rules

Same 32 companies, same reference sets, same market-data day and cache as `step4` (14 Dec 2026).
"Before" is the Step 4 state; "after" adds the ownership rules (D-065), the NTM-basis flag (D-066),
the peer-mix finding (D-068) and the peer-implied price (D-067).

- **P@10** = share of our 10 peers that the reference names.
- **R@10** = share of the reference's reachable peers that we found.

## 1. Hit rates

| Group | n | P@10 before | P@10 after | R@10 before | R@10 after |
|---|---|---|---|---|---|
| All with a reference | 25 | 0.396 | 0.404 | 0.351 | 0.354 |
| Competitor lists | 9 | 0.48 | 0.49 | 0.60 | 0.61 |
| Pay peer groups | 16 | 0.35 | 0.36 | 0.21 | 0.21 |
| Tuning split | 16 | 0.406 | 0.413 | 0.357 | 0.361 |
| Hold-out split | 9 | 0.378 | 0.389 | 0.340 | 0.343 |

Source: `summary.json`, `results.json` in this folder; before from `../step2_after/summary.json`.

The top 10 changed for four companies, each time because a company that is not independent left the
list and the next candidate moved up:

| Target | Left out | Why |
|---|---|---|
| Unilever | Hindustan Unilever; Christian Dior | listed subsidiary of the target; holding company of LVMH |
| LVMH | Christian Dior | holding company of the target (same revenue) |
| Honeywell | a company carrying its name | the provider names Honeywell as its parent |
| Porsche AG | Porsche Automobil Holding | named parent of Volkswagen with no revenue of its own |

Unilever: P@10 0.80 to 0.90, R@10 0.47 to 0.53. With 25 companies one changed peer moves a mean by
0.004, so the aggregate change is small by construction; the point of the rule is correctness of the
list, not the hit rate.

## 2. Valuation fit of the automatic set

Median gap between the target's multiple and the peer median, as a factor (1.00x = identical),
all 32 companies: EV/EBITDA LTM 1.30x (1.32x before), EV/Revenue LTM 1.44x, P/E NTM 1.36x (1.36x before).

## 3. Comparability verdicts on the automatic sets

| Rule | ok | caution | poor |
|---|---|---|---|
| Numbers only: margin, growth, valuation (Step 3) | 21 | 8 | 3 |
| With the ownership and peer-mix findings (now) | 11 | 17 | 4 |

- **Peer mix** (30% or more of the peers are a different kind of business) is flagged on 12 sets:
  Apple, Microsoft, Tesla, Prologis, Berkshire Hathaway, Union Pacific, LVMH, SAP, Nintendo, Sony,
  Tencent, Renesas.
- **Ownership** is flagged on 5 sets: a Coca-Cola bottler next to Coca-Cola (shared name, closely
  held); a holding structure in Berkshire's set; Suzuki and Maruti Suzuki in Porsche AG's set; Exxon
  Mobil and Imperial Oil in Shell's set; Deutsche Telekom and T-Mobile US in Tencent's set.
- Both findings raise an ok to caution and never produce a poor. The one new poor is Honeywell: with
  its namesake gone, the new peer moves the implied-price gap over the 50% line, which together with
  the growth gap it already had makes two lines of evidence.

Source: `verdicts_and_target_prices.json` (one row per company: level, findings, peer-implied low /
mid / high, current price, and the mid under a 30/30/10/10/10/10 tilt to EV/EBITDA and P/E NTM).

## 4. Peer-implied price: equal weights against a tilt

Across the 32 companies, tilting the weights to EV/EBITDA LTM and P/E NTM (30% each, 10% for the
others) moves the mid price by a median of 3.3% (more than 5% for 10 companies, more than 10% for 5,
at most 15%). The median distance between the peer-implied price and the market price is 0.35 with
either weighting. Taken one at a time, EV/EBITDA LTM is the multiple closest to market (a factor of
1.31), then EV/EBIT LTM and P/E NTM (1.36), EV/Revenue NTM (1.39) and LTM (1.40), and P/E LTM (1.44).
Equal weights stay the default (D-067).

## 5. What this does not show

- Distance to the market price is not a test of the peer-implied price: a company can deserve its
  premium. It only shows that the two weightings behave alike.
- The verdict thresholds, including the new 30% line, were set on these same 32 large companies.
- One market-data day.
