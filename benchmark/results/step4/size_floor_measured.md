# Adaptive size floor: measured

Question: does lowering the size-band edge from 0.1x only until N = 20 candidates pass (never below $50bn, `PeerConfig.size_min_candidates=20`) beat the fixed $50bn floor (D-055)? The step-3 simulation tied on precision and recall and did not measure valuation fit. This run measures it.

## Recommendation

**Keep the fixed floor for now; do not adopt N=20 as the default on this evidence.** N=20 is better for Apple, the case that motivated the work, and it improves the average valuation fit of the three mega caps. But the gains are small, rest on three companies, and are partly offset by Tesla and by a worse margin match. Treat it as promising, not proven. The owner decides.

- Apple: EV/EBITDA gap to the peer median falls from +0.87 to +0.53 (log), EV/Revenue from +0.69 to +0.40, P/E NTM from +0.63 to +0.53. AT&T, Verizon and Adobe drop out of the top 10; Meta, American Express and Arista come in (Intel and Cisco stay). Precision 0.50 to 0.60 (one more hit).
- Over the three mega caps where the policies differ (AAPL, NVDA, MSFT) the average absolute gap shrinks on all three multiples (EV/EBITDA 0.32 to 0.22, EV/Revenue 0.39 to 0.35, P/E NTM 0.60 to 0.47). Microsoft is slightly worse on precision (0.90 to 0.80) and EV/EBITDA (-0.05 to -0.08), better on P/E.
- Tesla gets worse on EV/EBITDA (+1.81 to +2.13); its peers (Toyota, GM, Hyundai and other carmakers) are replaced by large industrials such as Boeing, Siemens and Siemens Energy. Over the four companies with an EV/EBITDA gap in both policies and a moved set (AAPL, NVDA, MSFT, TSLA) the average absolute gap is unchanged (0.695 versus 0.698).
- The median EBITDA-margin gap to the target is worse in the mega caps (13.1pp to 16.0pp for AAPL, NVDA, MSFT): the narrower band drops small companies that happened to have a similar margin.
- The other five companies (V, JPM, XOM, JNJ, ASML) move by zero to two names or keep identical top 10s, because 0.1x already leaves 21 or more candidates. Note that with N=20 these now use 0.1x (or the 20th-largest cap above it) instead of $50bn as the edge; the lists and the fit are the same, except JPM (EV/Revenue -0.61 to -0.36).
- One name moves precision by 0.1, and only eight companies have a reference set. Treat a difference of 0.1 as noise.

## How it was measured

`benchmark.run_one` (the benchmark machinery, 10 companies where the floor binds) with `PeerConfig(top_n=10, min_peers=10, size_min_candidates=N)`, N = 0 (fixed floor) and N = 20, same universe, descriptions, market-data cache (dated 14 Dec 2026) and FX. Valuation fit is `ln(target multiple / peer median)` for the algorithm's top 10, as the benchmark reports it. "Median margin gap" is the median absolute EBITDA-margin gap of the top 10 to the target (JPM has no target margin).

Check: the fixed-floor (N=0) top 10, precision, recall and EV/EBITDA gap reproduce `benchmark/results/step2_after/results.json` for all 10 companies (identical top 10 lists). This includes the new duplicate-listing rule (Part A), which did not change any of these ten lists. All downloads succeeded; no rate limiting was hit. Nothing is partial.

## Results

Lower edge in USD and as a multiple of the target; in band = candidates after duplicate removal.

| Company | Policy | Lower edge | In band | P@10 | R@10 | EV/EBITDA gap | EV/Revenue gap | P/E NTM gap | Median margin gap | Median peer cap |
|---|---|---|---|---|---|---|---|---|---|---|
| AAPL | fixed $50bn | $50bn | 57 | 0.50 | 0.36 | +0.87 | +0.69 | +0.63 | 3.8pp | $377bn |
| AAPL | N=20 | $202bn | 20 | 0.60 | 0.43 | +0.53 | +0.40 | +0.53 | 5.6pp | $580bn |
| NVDA | fixed $50bn | $50bn | 53 | 0.30 | 0.21 | -0.05 | +0.06 | -1.01 | 14.9pp | $598bn |
| NVDA | N=20 | $184bn | 20 | 0.40 | 0.29 | -0.05 | +0.25 | -0.82 | 16.9pp | $598bn |
| MSFT | fixed $50bn | $50bn | 56 | 0.90 | 0.69 | -0.05 | +0.40 | +0.16 | 20.5pp | $297bn |
| MSFT | N=20 | $182bn | 20 | 0.80 | 0.62 | -0.08 | +0.40 | +0.05 | 25.5pp | $383bn |
| TSLA | fixed $50bn | $50bn | 38 | n/a | n/a | +1.81 | +2.04 | +2.49 | 1.7pp | $92bn |
| TSLA | N=20 | $90bn | 20 | n/a | n/a | +2.13 | +1.94 | +2.28 | 4.1pp | $150bn |
| BRK-B | fixed $50bn | $50bn | 38 | n/a | n/a | n/a | -0.77 | +0.63 | 6.1pp | $118bn |
| BRK-B | N=20 | $100bn | 20 | n/a | n/a | n/a | -0.85 | +0.43 | 3.4pp | $219bn |
| V | fixed $50bn | $50bn | 42 | 0.50 | 0.24 | +0.27 | +1.84 | +1.02 | 3.7pp | $190bn |
| V | N=20 | $80bn (0.1x) | 32 | 0.50 | 0.24 | +0.27 | +1.84 | +1.02 | 3.7pp | $190bn |
| JPM | fixed $50bn | $50bn | 43 | 0.40 | 0.67 | n/a | -0.61 | +0.14 | n/a | $240bn |
| JPM | N=20 | $80bn (0.1x) | 25 | 0.40 | 0.67 | n/a | -0.36 | +0.21 | n/a | $252bn |
| XOM | fixed $50bn | $50bn | 39 | 0.40 | 1.00 | +0.46 | +0.72 | +0.47 | 4.5pp | $130bn |
| XOM | N=20 | $62bn (0.1x) | 34 | 0.40 | 1.00 | +0.46 | +0.72 | +0.47 | 4.5pp | $130bn |
| JNJ | fixed $50bn | $50bn | 43 | 0.60 | 0.32 | +0.26 | +0.32 | +0.38 | 5.0pp | $169bn |
| JNJ | N=20 | $62bn (0.1x) | 32 | 0.60 | 0.32 | +0.26 | +0.32 | +0.38 | 5.0pp | $169bn |
| ASML.AS | fixed $50bn | $50bn | 23 | 0.50 | 0.25 | +0.24 | +0.34 | +0.20 | 9.3pp | $160bn |
| ASML.AS | N=20 | $51bn (0.1x) | 21 | 0.50 | 0.25 | +0.24 | +0.34 | +0.20 | 9.3pp | $160bn |

The in-band counts, edges and margin gaps match the step-3 simulation for AAPL, NVDA, MSFT, TSLA and BRK-B (20 candidates, same edges).

Averages of absolute values (n = companies with a value under both policies):

| Group | Metric | Fixed $50bn | N=20 |
|---|---|---|---|
| AAPL, NVDA, MSFT (n=3) | P@10 | 0.57 | 0.60 |
| | R@10 | 0.42 | 0.44 |
| | EV/EBITDA gap | 0.32 | 0.22 |
| | EV/Revenue gap | 0.39 | 0.35 |
| | P/E NTM gap | 0.60 | 0.47 |
| | Median margin gap | 13.1pp | 16.0pp |
| All 10 companies | P@10 (n=8) | 0.51 | 0.53 |
| | R@10 (n=8) | 0.47 | 0.48 |
| | EV/EBITDA gap (n=8) | 0.50 | 0.50 |
| | EV/Revenue gap (n=10) | 0.78 | 0.74 |
| | P/E NTM gap (n=10) | 0.71 | 0.64 |
| | Median margin gap (n=9) | 7.7pp | 8.7pp |

## Limits

- Ten companies, three of which actually change materially (AAPL, NVDA, MSFT) plus TSLA and BRK-B. One name moves precision by 0.1.
- The fit gains are mostly Apple (-0.34 on EV/EBITDA) and P/E for NVIDIA and Apple; Tesla goes the other way. The peer-median multiple of a 10-name set is itself noisy.
- Reference sets are pay and industry peer lists that mix sizes; precision and recall are a weak yardstick for a size policy. TSLA and BRK-B have no reachable reference peers.
- Market data is the cache dated 14 Dec 2026; counts and caps will move. The count of N depends on the screened pool (capped at 150 screens), and unreliable market caps are excluded before counting.
- The default stays `size_min_candidates = 0`. To adopt N=20, change the default in `PeerConfig` and record it in `DECISIONS.md` as an amendment to D-055.

Scratch scripts and per-company JSON: `/private/tmp/claude-501/s/534769008015/scratchpad/fix_sel/` (`b2.py`, `agg.py`, `b2/`).
