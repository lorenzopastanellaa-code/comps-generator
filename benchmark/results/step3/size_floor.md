# Size floor for the largest companies: fixed $50bn or adaptive?

Question: should the lower edge of the size band (0.1x the target's market cap, never above $50bn, D-055) keep a fixed $50bn floor, or move only as far down as needed until about N candidates pass?

## Recommendation

Use a hybrid: lower the edge from 0.1x only until 20 candidates pass, and never go below $50bn. It is preferred on design grounds but not proven. On this test the hit rates are a statistical tie with the fixed floor, the adaptive sets are more size-coherent, and valuation fit was not re-measured. Re-run the benchmark once with the policy (fit for Apple, NVIDIA and Microsoft) before adopting it; if Apple's EV/EBITDA gap does not come down from +0.87, keep the fixed $50bn.

N=10 and N=15 are not recommended. At N=10 the band holds exactly 10 candidates, so the "top 10" is every candidate and the score ranks nothing. At N=15 the default top-15 list is every candidate. N=20 is the smallest value that leaves the score some choice.

## How this was simulated

- `python -m comps.peers.tune collect` was run on all 32 benchmark companies (market-data cache, no new downloads). It saves every candidate at or above $50bn with its raw inputs, plus the band applied per target.
- The floor binds when the target is above $500bn (0.1x would then be above $50bn). Ten benchmark companies qualify: AAPL, NVDA, MSFT, TSLA, BRK-B, V, JPM, XOM, JNJ, ASML. Target market cap is recovered as $50bn divided by the stored lower multiple.
- Policy edge: fixed = $50bn. Adaptive N = the market cap of the N-th largest candidate, but never above 0.1x the target. Candidates below the edge are removed, size points are recomputed on the band (edge / target cap up to 10x) with the same weights (size 21 of 100) using the existing re-scoring code, and the top 10 is taken. The fixed policy reproduces the stored step-2 top 10 and precision for all 10 companies, which checks the machinery.
- Every one of the 10 has at least 23 candidates at or above $50bn, so a hybrid never needed to go below $50bn. Pure adaptive and hybrid are therefore identical in this data; they differ only when fewer than N pass at $50bn (see edge cases).
- Precision and recall are against the reference sets; TSLA and BRK-B have no reachable reference peers, so they count only in the size and margin columns. "Median margin gap" is the median absolute EBITDA-margin gap of the top 10 to the target (JPM has no target margin).

## Results per company

| Company (market cap) | Policy | Lower edge | In band | P@10 | R@10 | Median top-10 size | Median top-10 peer cap | Median margin gap | Names shared with fixed |
|---|---|---|---|---|---|---|---|---|---|
| AAPL ($4,921bn) | 0.1x, no floor (reference only) | $492bn (0.100x) | 9 | 0.33 | 0.21 | 0.175x | $859bn | 23.6pp | 4/10 |
| AAPL ($4,921bn) | Fixed $50bn (now) | $50bn (0.010x) | 57 | 0.50 | 0.36 | 0.077x | $377bn | 3.8pp | 10/10 |
| AAPL ($4,921bn) | Adaptive N=10 | $464bn (0.094x) | 10 | 0.40 | 0.29 | 0.169x | $830bn | 17.9pp | 5/10 |
| AAPL ($4,921bn) | Adaptive N=15 | $260bn (0.053x) | 15 | 0.50 | 0.36 | 0.152x | $748bn | 5.6pp | 6/10 |
| AAPL ($4,921bn) | Adaptive N=20 | $202bn (0.041x) | 20 | 0.60 | 0.43 | 0.118x | $580bn | 5.6pp | 7/10 |
| NVDA ($3,061bn) | 0.1x, no floor (reference only) | $306bn (0.100x) | 10 | 0.30 | 0.21 | 0.195x | $598bn | 17.8pp | 6/10 |
| NVDA ($3,061bn) | Fixed $50bn (now) | $50bn (0.016x) | 53 | 0.30 | 0.21 | 0.195x | $598bn | 14.9pp | 10/10 |
| NVDA ($3,061bn) | Adaptive N=10 | $306bn (0.100x) | 10 | 0.30 | 0.21 | 0.195x | $598bn | 17.8pp | 6/10 |
| NVDA ($3,061bn) | Adaptive N=15 | $252bn (0.082x) | 15 | 0.40 | 0.29 | 0.195x | $598bn | 16.9pp | 7/10 |
| NVDA ($3,061bn) | Adaptive N=20 | $184bn (0.060x) | 20 | 0.40 | 0.29 | 0.195x | $598bn | 16.9pp | 8/10 |
| MSFT ($3,267bn) | 0.1x, no floor (reference only) | $327bn (0.100x) | 6 | 0.83 | 0.38 | 0.725x | $2,368bn | 21.8pp | 4/10 |
| MSFT ($3,267bn) | Fixed $50bn (now) | $50bn (0.015x) | 56 | 0.90 | 0.69 | 0.091x | $297bn | 20.5pp | 10/10 |
| MSFT ($3,267bn) | Adaptive N=10 | $278bn (0.085x) | 10 | 0.70 | 0.54 | 0.177x | $580bn | 23.6pp | 6/10 |
| MSFT ($3,267bn) | Adaptive N=15 | $229bn (0.070x) | 15 | 0.80 | 0.62 | 0.177x | $580bn | 25.5pp | 7/10 |
| MSFT ($3,267bn) | Adaptive N=20 | $182bn (0.056x) | 20 | 0.80 | 0.62 | 0.117x | $383bn | 25.5pp | 7/10 |
| V ($801bn) | 0.1x, no floor (reference only) | $80bn (0.100x) | 32 | 0.50 | 0.24 | 0.237x | $190bn | 3.7pp | 10/10 |
| V ($801bn) | Fixed $50bn (now) | $50bn (0.062x) | 42 | 0.50 | 0.24 | 0.237x | $190bn | 3.7pp | 10/10 |
| V ($801bn) | Adaptive N=10 | $80bn (0.100x) | 32 | 0.50 | 0.24 | 0.237x | $190bn | 3.7pp | 10/10 |
| V ($801bn) | Adaptive N=15 | $80bn (0.100x) | 32 | 0.50 | 0.24 | 0.237x | $190bn | 3.7pp | 10/10 |
| V ($801bn) | Adaptive N=20 | $80bn (0.100x) | 32 | 0.50 | 0.24 | 0.237x | $190bn | 3.7pp | 10/10 |
| JPM ($804bn) | 0.1x, no floor (reference only) | $80bn (0.100x) | 25 | 0.40 | 0.67 | 0.314x | $252bn | n/app | 9/10 |
| JPM ($804bn) | Fixed $50bn (now) | $50bn (0.062x) | 43 | 0.40 | 0.67 | 0.298x | $240bn | n/app | 10/10 |
| JPM ($804bn) | Adaptive N=10 | $80bn (0.100x) | 25 | 0.40 | 0.67 | 0.314x | $252bn | n/app | 9/10 |
| JPM ($804bn) | Adaptive N=15 | $80bn (0.100x) | 25 | 0.40 | 0.67 | 0.314x | $252bn | n/app | 9/10 |
| JPM ($804bn) | Adaptive N=20 | $80bn (0.100x) | 25 | 0.40 | 0.67 | 0.314x | $252bn | n/app | 9/10 |
| TSLA ($1,380bn) | 0.1x, no floor (reference only) | $138bn (0.100x) | 10 | n/a | n/a | 0.126x | $174bn | 10.6pp | 3/10 |
| TSLA ($1,380bn) | Fixed $50bn (now) | $50bn (0.036x) | 38 | n/a | n/a | 0.066x | $92bn | 1.7pp | 10/10 |
| TSLA ($1,380bn) | Adaptive N=10 | $138bn (0.100x) | 10 | n/a | n/a | 0.126x | $174bn | 10.6pp | 3/10 |
| TSLA ($1,380bn) | Adaptive N=15 | $98bn (0.071x) | 15 | n/a | n/a | 0.117x | $161bn | 7.1pp | 4/10 |
| TSLA ($1,380bn) | Adaptive N=20 | $90bn (0.065x) | 20 | n/a | n/a | 0.108x | $150bn | 4.1pp | 6/10 |
| BRK-B ($1,191bn) | 0.1x, no floor (reference only) | $119bn (0.100x) | 15 | n/a | n/a | 0.184x | $219bn | 5.6pp | 5/10 |
| BRK-B ($1,191bn) | Fixed $50bn (now) | $50bn (0.042x) | 38 | n/a | n/a | 0.099x | $118bn | 6.1pp | 10/10 |
| BRK-B ($1,191bn) | Adaptive N=10 | $119bn (0.100x) | 15 | n/a | n/a | 0.184x | $219bn | 5.6pp | 5/10 |
| BRK-B ($1,191bn) | Adaptive N=15 | $119bn (0.100x) | 15 | n/a | n/a | 0.184x | $219bn | 5.6pp | 5/10 |
| BRK-B ($1,191bn) | Adaptive N=20 | $100bn (0.084x) | 20 | n/a | n/a | 0.184x | $219bn | 3.4pp | 6/10 |
| XOM ($622bn) | 0.1x, no floor (reference only) | $62bn (0.100x) | 34 | 0.40 | 1.00 | 0.209x | $130bn | 4.5pp | 9/10 |
| XOM ($622bn) | Fixed $50bn (now) | $50bn (0.080x) | 39 | 0.40 | 1.00 | 0.209x | $130bn | 4.5pp | 10/10 |
| XOM ($622bn) | Adaptive N=10 | $62bn (0.100x) | 34 | 0.40 | 1.00 | 0.209x | $130bn | 4.5pp | 9/10 |
| XOM ($622bn) | Adaptive N=15 | $62bn (0.100x) | 34 | 0.40 | 1.00 | 0.209x | $130bn | 4.5pp | 9/10 |
| XOM ($622bn) | Adaptive N=20 | $62bn (0.100x) | 34 | 0.40 | 1.00 | 0.209x | $130bn | 4.5pp | 9/10 |
| JNJ ($622bn) | 0.1x, no floor (reference only) | $62bn (0.100x) | 32 | 0.60 | 0.32 | 0.272x | $169bn | 5.0pp | 10/10 |
| JNJ ($622bn) | Fixed $50bn (now) | $50bn (0.080x) | 43 | 0.60 | 0.32 | 0.272x | $169bn | 5.0pp | 10/10 |
| JNJ ($622bn) | Adaptive N=10 | $62bn (0.100x) | 32 | 0.60 | 0.32 | 0.272x | $169bn | 5.0pp | 10/10 |
| JNJ ($622bn) | Adaptive N=15 | $62bn (0.100x) | 32 | 0.60 | 0.32 | 0.272x | $169bn | 5.0pp | 10/10 |
| JNJ ($622bn) | Adaptive N=20 | $62bn (0.100x) | 32 | 0.60 | 0.32 | 0.272x | $169bn | 5.0pp | 10/10 |
| ASML.AS ($505bn) | 0.1x, no floor (reference only) | $51bn (0.100x) | 21 | 0.50 | 0.25 | 0.316x | $160bn | 9.3pp | 10/10 |
| ASML.AS ($505bn) | Fixed $50bn (now) | $50bn (0.099x) | 23 | 0.50 | 0.25 | 0.316x | $160bn | 9.3pp | 10/10 |
| ASML.AS ($505bn) | Adaptive N=10 | $51bn (0.100x) | 21 | 0.50 | 0.25 | 0.316x | $160bn | 9.3pp | 10/10 |
| ASML.AS ($505bn) | Adaptive N=15 | $51bn (0.100x) | 21 | 0.50 | 0.25 | 0.316x | $160bn | 9.3pp | 10/10 |
| ASML.AS ($505bn) | Adaptive N=20 | $51bn (0.100x) | 21 | 0.50 | 0.25 | 0.316x | $160bn | 9.3pp | 10/10 |

Average over the three mega caps where the policies actually diverge (AAPL, NVDA, MSFT):

| Policy | P@10 | R@10 | Median top-10 size | Median margin gap |
|---|---|---|---|---|
| 0.1x, no floor (reference) | 0.49 | 0.27 | 0.365x | 21.1pp |
| Fixed $50bn | 0.57 | 0.42 | 0.121x | 13.1pp |
| Adaptive N=10 | 0.47 | 0.35 | 0.180x | 19.8pp |
| Adaptive N=15 | 0.57 | 0.42 | 0.175x | 16.0pp |
| Adaptive N=20 | 0.60 | 0.44 | 0.143x | 16.0pp |

Over all 8 companies that have a reference set: precision / recall are 0.512 / 0.467 (fixed), 0.525 / 0.475 (N=20), 0.512 / 0.466 (N=15) and 0.475 / 0.439 (N=10). The five companies between $500bn and $1tn (V, JPM, XOM, JNJ, ASML) are unchanged or differ by one name under every N, because 0.1x already leaves 21 to 34 candidates.

Top 10 for the companies where the policies differ most:

**AAPL**

- 0.1x, no floor (reference only): GOOG, MSFT, BRK-A, AMD, META, V, MA, MU, 000660.KS
- Fixed $50bn (now): GOOG, INTC, T, AMD, BRK-A, CSCO, MSFT, NFLX, ADBE, VZ
- Adaptive N=10: GOOG, MSFT, BRK-A, AMD, CSCO, META, V, MA, MU, 000660.KS
- Adaptive N=15: GOOG, INTC, MSFT, BRK-A, AMD, CSCO, META, 0700.HK, V, BAC
- Adaptive N=20: GOOG, INTC, MSFT, BRK-A, AMD, CSCO, NFLX, META, AXP, ANET

**NVDA**

- 0.1x, no floor (reference only): AVGO, MSFT, AMD, MU, 000660.KS, MA, ASML.AS, 688825.SS, CSCO, PLTR
- Fixed $50bn (now): AVGO, MSFT, INTC, AMD, MU, 000660.KS, MA, 688256.SS, DELL, 0981.HK
- Adaptive N=10: AVGO, MSFT, AMD, MU, 000660.KS, MA, ASML.AS, 688825.SS, CSCO, PLTR
- Adaptive N=15: AVGO, MSFT, AMD, INTC, MU, 000660.KS, MA, ASML.AS, ORCL, 688825.SS
- Adaptive N=20: AVGO, MSFT, INTC, AMD, MU, 000660.KS, MA, DELL, ASML.AS, ORCL

**MSFT**

- 0.1x, no floor (reference only): NVDA, AVGO, GOOG, AAPL, CSCO, AMD
- Fixed $50bn (now): ORCL, AVGO, NVDA, IBM, CRM, INTC, ADBE, GOOG, AAPL, NDAQ
- Adaptive N=10: ORCL, NVDA, AVGO, GOOG, AAPL, INTC, CSCO, AMD, RTX, BAC
- Adaptive N=15: ORCL, AVGO, NVDA, IBM, GOOG, AAPL, INTC, CSCO, AMD, CRWD
- Adaptive N=20: ORCL, AVGO, NVDA, IBM, GOOG, AAPL, INTC, SAP.DE, DELL, CSCO

**TSLA**

- 0.1x, no floor (reference only): 7203.T, CAT, AIR.DE, SIE.DE, 3750.HK, ABBN.SW, DIS, RR.L, T, SAF.PA
- Fixed $50bn (now): 7203.T, GM, 005380.KS, 1211.HK, CAT, 0300.HK, CVNA, PWR, AIR.DE, UPS
- Adaptive N=10: 7203.T, CAT, AIR.DE, SIE.DE, 3750.HK, ABBN.SW, DIS, RR.L, T, SAF.PA
- Adaptive N=15: 7203.T, CAT, 0300.HK, AIR.DE, BA, ENR.DE, SIE.DE, 3750.HK, ABBN.SW, RR.L
- Adaptive N=20: 7203.T, CAT, 0300.HK, AIR.DE, PWR, UPS, BA, ENR.DE, SIE.DE, 3750.HK

**BRK-B**

- 0.1x, no floor (reference only): INTC, CB, WELL, AAPL, ALV.DE, JPM, BAC, APH, MS, BLK
- Fixed $50bn (now): MFC.TO, CB, INTC, WELL, MRSH, ALL, ALV.DE, BN.TO, TRV, AAPL
- Adaptive N=10: INTC, CB, WELL, AAPL, ALV.DE, JPM, BAC, APH, MS, BLK
- Adaptive N=15: INTC, CB, WELL, AAPL, ALV.DE, JPM, BAC, APH, MS, BLK
- Adaptive N=20: INTC, CB, WELL, MRSH, ALV.DE, AAPL, JPM, BAC, APH, MS

## Valuation fit

Only the fixed floor was measured (step-2 results). EV/EBITDA log gap to the peer median: AAPL +0.87 (reference peers +0.60), NVDA -0.05, MSFT -0.05, TSLA +1.81, V +0.27, XOM +0.46, JNJ +0.26, ASML +0.24 (JPM and BRK-B have no value). For the adaptive policies fit was not re-measured. It carries over only where the top 10 equals the fixed set: V, JNJ and ASML under every N. For AAPL, NVDA and MSFT the adaptive top 10 shares only 5 to 8 of 10 names with the fixed set, so fit is unknown.

## What the evidence says

1. Hit rates are a tie. At N=20 versus fixed, Apple gains one hit, NVIDIA gains one and Microsoft loses one. Eight reference sets cannot separate that from noise. The reference sets are also pay peer groups that mix sizes, which tends to favour looser (lower) edges.
2. Size coherence is better under adaptive. Apple's median top-10 peer is $377bn under the fixed floor and $580bn at N=20; its smallest top-10 peer is 0.016x the target under fixed and 0.041x at N=20. The fixed band spans three orders of magnitude (0.01x to 10x), so size points barely separate a $100bn company from a $400bn one; a narrower band restores that. This is the mechanism behind Intel, AT&T and Verizon entering Apple's list.
3. EBITDA-margin similarity is worse under adaptive for AAPL and MSFT (Apple 3.8pp to 5.6pp, Microsoft 20.5pp to 25.5pp), because smaller candidates that happen to be margin-close drop out. This is the cost and the reason fit must be re-measured.
4. Against the old pure 0.1x rule, both new policies are far better on recall (0.27 to 0.42 fixed, 0.44 at N=20, mega-cap average) and on having enough candidates (6 for Microsoft and 9 for Apple at 0.1x).

## Explainability

One funnel line, in the same place as today's note. Adaptive wording: "size floor applied: lower edge lowered from 0.1x ($492bn) to $202bn, the level at which 20 candidates pass (never below $50bn)". When the limit is reached: "size floor applied: lower edge $50bn (limit); only 14 candidates pass". When 0.1x already yields 20 or more, no note, as today. The edge is a number a reader can check against the candidate table (the smallest in-band candidate sits at the edge).

## Stability

- Fixed $50bn: moving the edge by 10 percent (to $45bn or $55bn) changes at most 1 of the top 10 for the five mega caps tested. Only 1 to 6 candidates sit within $45bn to $55bn.
- Adaptive: the edge is set by one company's market cap. Removing or adding one candidate (N-1 or N+1) changes 0 or 1 of the top 10 in all 15 cases tested (AAPL, NVDA, MSFT, TSLA, BRK-B at N=10/15/20). The set does not jump, because the edge moves only to the next candidate's cap and every candidate's size points shift slightly. The gap between the N-th and (N+1)-th cap can be as small as 1 to 3bn (MSFT N=15, AAPL N=20, BRK-B N=10), so the edge value itself is noisy, but the effect on the list is small.
- Fragility to watch: the count depends on the screened pool (capped at 150 screens) and on market-cap quality. Unreliable market caps are already excluded before counting; the implementation must keep it that way.
- The rule is continuous across the $500bn point: just under it the edge is 0.1x, just above it slightly below.

## Companies between about $100bn and $500bn

The fixed floor does not bind there (0.1x is $10bn to $50bn). The adaptive rule only acts if fewer than N candidates pass at 0.1x. The 22 benchmark companies where the floor did not bind have 26 to 92 candidates at 0.1x (smallest: PLD 26, UNP 36), so any N up to 20 changes nothing for them. Their market caps were not stored by `collect`, so this rests on candidate counts, not on a list of caps. A company in this range with fewer than N candidates would get a lower edge (never below $50bn) where today it gets only a warning; that is an improvement in principle but untested here.

## Edge cases

- Fewer than N candidates even at $50bn: the hybrid stops at $50bn and keeps the existing "only n candidates passed" warning (`min_peers`). Not observed (minimum 23 at $50bn). A pure adaptive rule would go below $50bn; that could not be simulated (candidates were collected only at or above $50bn) and brings back the small, low-multiple companies D-055 was written to avoid, so it is not recommended.
- Pool dependence: the stage-1 pool is built from companies in size buckets compatible with the widest edge. The simulation re-ranks that fixed pool; a real run with a higher edge would not change the pre-filter (the code change below keeps it at the floor), so this is a limit of the test only for the raw 0.1x reference rows.
- N relative to the list size: default `top_n` is 15 and the benchmark scores the top 10, so N must exceed both; N=20 does.
- The candidate sitting exactly at the edge gets 0 size points; this is how the existing size score works.

## Code change this would need (not made)

All in `comps/peers/select.py`:

1. `PeerConfig` (around line 123): add `size_min_candidates: int = 20`, the number of candidates the edge is lowered to reach. Value 0 gives today's fixed floor; `tune.py collect` should pass 0 so it keeps collecting every candidate at or above $50bn.
2. `select_peers`, lines 498 to 501: keep this block, but read its result as the widest edge allowed (`lo_floor`). The pre-filter (line 520) and the pool keep using it, so no extra market-data calls are needed.
3. After line 565 (`_dedupe_live`, so the count is of distinct companies; unreliable caps are already out): if `size_min_candidates > 0` and the lower multiple is the default, take `caps = sorted(m for _, m in passing.values(), reverse=True)`; if at least N caps are at or above `lo_x * t.market_cap_usd` the edge stays at 0.1x; else the edge is `max(lo_floor, caps[N-1])` when `len(caps) >= N`, otherwise `lo_floor`. Drop candidates below the edge from `passing`, set `lo_usd = edge` and `band = (lo_usd / t.market_cap_usd, hi_x)`. The scoring call (line 583) and the stored band (line 640) then use the applied band automatically.
4. The `In size band` funnel text (lines 553 to 558) is written before the dedupe at 565; move it after the narrowing and replace the floor sentence (lines 554 to 556) with the adaptive wording above. Update `PeerSelection.size_floor_note` (lines 185 to 191) the same way, since the app, CLI and Excel read it.
5. Line 569: the `min_peers` warning stays, evaluated after narrowing.
6. `DECISIONS.md`: a new entry amending D-055, and a benchmark re-run with `size_min_candidates=20` to measure fit before accepting it.

No per-ticker rule is involved: the edge is a function of the candidate count only.

## Caveats

- Ten floored companies, eight with reference sets; one name moves precision by 0.1, so treat differences of 0.1 as noise.
- Fit (EV/EBITDA, EV/Revenue, P/E) was not re-measured for any adaptive policy.
- The "0.1x, no floor" rows are re-scored from candidates collected at or above $50bn with the pool built for the $50bn floor; they match the earlier published Microsoft figures (6 candidates, 0.83 / 0.38) but are only a reference.
- Reference sets are pay and industry peer lists that mix sizes; they are a weak yardstick for a size policy.
- Market data is the 24-hour cache dated 14 Dec 2026; caps and counts will move.

Scratch files: `/private/tmp/claude-501/s/534769008015/scratchpad/floor/` (`sim.py`, `sim.csv`, `collect/`).
