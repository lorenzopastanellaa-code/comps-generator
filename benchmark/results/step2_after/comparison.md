# Peer-selection benchmark: before and after Step 2

Before = the classification-first screen (`step1_baseline`). After = the two-stage, business-model-first
screen (`step2_after`), including the data-hygiene rules and the size floor (DECISIONS D-053 to D-055).
Run on 14 Dec 2026 with the same market data as the baseline (24-hour cache).

P@10 = share of our 10 peers that the reference names. R@10 = share of the reference's reachable peers we
found. "lr" = log of (target multiple / peer median): 0 is a perfect fit, ±0.69 is a factor of two.

| Group | n | P@10 before | P@10 after | R@10 before | R@10 after |
|---|---|---|---|---|---|
| All with a reference | 25 | 0.38 | 0.40 | 0.28 | 0.35 |
| Industry refs | 9 | 0.39 | 0.48 | 0.45 | 0.60 |
| Pay refs | 16 | 0.37 | 0.35 | 0.19 | 0.21 |
| Tune split (with refs) | 16 | 0.39 | 0.41 | 0.31 | 0.36 |
| Hold-out split (with refs) | 9 | 0.35 | 0.38 | 0.23 | 0.34 |

| Fit (all 32, algorithm's peers) | median gap before | after | off >2x before | after |
|---|---|---|---|---|
| EV/EBITDA (all) | 1.23x | 1.32x | 15% | 14% |
| EV/Revenue (all) | 1.38x | 1.44x | 22% | 22% |
| P/E NTM (all) | 1.38x | 1.36x | 25% | 16% |
| EV/EBITDA (hold-out) | 1.86x | 1.48x | 29% | 29% |
| EV/Revenue (hold-out) | 1.41x | 1.34x | 33% | 11% |
| P/E NTM (hold-out) | 1.88x | 1.67x | 33% | 11% |
| EV/EBITDA (tune) | 1.22x | 1.31x | 10% | 10% |
| EV/Revenue (tune) | 1.37x | 1.45x | 17% | 26% |
| P/E NTM (tune) | 1.35x | 1.36x | 22% | 17% |

| Ticker | Split | P@10 b→a | R@10 b→a | EV/EBITDA lr b→a | EV/Rev lr b→a | P/E lr b→a | target margin | peer margin b→a | top-10 after |
|---|---|---|---|---|---|---|---|---|---|
| AAPL | holdout | 0.60→0.50 | 0.21→0.36 | +0.62→+0.87 | +0.03→+0.69 | +0.84→+0.63 | 36% | 60%→34% | GOOG, INTC, T, AMD, BRK-A, CSCO, MSFT, NFLX, ADBE, VZ |
| NVDA | holdout | 0.43→0.30 | 0.21→0.21 | +0.02→-0.05 | +0.04→+0.06 | -0.63→-1.01 | 67% | 59%→56% | AVGO, MSFT, INTC, AMD, MU, 000660.KS, MA, 688256.SS, DELL, 0981.HK |
| MSFT | holdout | 0.43→0.90 | 0.23→0.69 | +0.10→-0.05 | -0.06→+0.40 | +0.61→+0.16 | 59% | 60%→39% | ORCL, AVGO, NVDA, IBM, CRM, INTC, ADBE, GOOG, AAPL, NDAQ |
| ADBE | holdout | 0.50→0.30 | 0.22→0.13 | -0.75→-0.39 | -0.59→-0.15 | -0.87→-0.66 | 38% | 32%→30% | INTU, CRM, 9999.HK, 688256.SS, ADSK, PTC, FFIV, GDDY, 7751.T, DOCN |
| V | tune | 0.50→0.50 | 0.24→0.24 | +0.02→+0.27 | +1.79→+1.84 | +0.85→+1.02 | 69% | 47%→66% | MA, AXP, ICE, CME, JPM, C, 3968.HK, COF, 1398.HK, NVDA |
| JPM | holdout | 0.20→0.40 | 0.33→0.67 | –→– | +0.14→-0.61 | +0.34→+0.14 | – | –→– | BAC, HSBA.L, RY.TO, MS, C, 8411.T, 0939.HK, UBSG.SW, GS, BNY |
| PLD | tune | 0.40→0.10 | 0.20→0.05 | +0.10→+0.13 | +0.14→+0.12 | +0.05→+0.21 | 70% | 65%→68% | PSA, SGRO.L, SPG, EXR, VICI, VTR, KIM, GMG.AX, WPC, WELL |
| KO | tune | 0.50→0.50 | 0.29→0.29 | +0.44→+0.45 | +0.44→+0.81 | +0.33→+0.43 | 34% | 30%→31% | PEP, ABI.BR, MNST, DGE.L, ABEV3.SA, AZN.L, PG, NESN.SW, CCEP.L, JNJ |
| TSLA | tune | –→– | –→– | +1.99→+1.81 | +1.41→+2.04 | +1.97→+2.49 | 10% | 19%→11% | 7203.T, GM, 005380.KS, 1211.HK, CAT, 0300.HK, CVNA, PWR, AIR.DE, UPS |
| BRK-B | tune | –→– | –→– | –→– | -0.15→-0.77 | +0.86→+0.63 | 30% | 66%→27% | MFC.TO, CB, INTC, WELL, MRSH, ALL, ALV.DE, BN.TO, TRV, AAPL |
| NKE | tune | 0.00→0.00 | 0.00→0.00 | +0.12→-0.02 | -0.64→-0.50 | +0.30→+0.47 | 11% | 17%→13% | ADS.DE, 2020.HK, RL, VFC, AS, LEVI, HM-B.ST, TITAN.NS, 7936.T, 000333.SZ |
| CAT | tune | 0.30→0.30 | 0.17→0.17 | -0.19→-0.20 | -0.17→-0.38 | -0.41→-0.34 | 22% | 19%→22% | DE, PH, SIE.DE, CMI, RR.L, ITW, WAB, ETN, ATCO-A.ST, GE |
| XOM | tune | 0.43→0.40 | 0.75→1.00 | +0.14→+0.46 | +0.09→+0.72 | +0.22→+0.47 | 20% | 22%→19% | CVX, SHEL.L, IMO.TO, TTE.PA, VLO, MPC, BP.L, COP, 0857.HK, PSX |
| HON | tune | 0.20→0.30 | 0.11→0.17 | -0.16→-0.32 | -0.45→-0.63 | +0.12→+0.12 | 24% | 22%→22% | HONA, MMM, ROK, PH, NOC, EMR, RR.L, ETN, WWD, XYL |
| UNP | tune | 0.60→0.40 | 0.38→0.25 | +0.18→+0.05 | +0.20→+0.40 | +0.04→+0.13 | 50% | 46%→51% | CP.TO, CNR.TO, NSC, CSX, BHP.AX, 9022.T, 8058.T, GMEXICOB.MX, NEM, ODFL |
| JNJ | tune | 0.70→0.60 | 0.37→0.32 | +0.20→+0.26 | +0.13→+0.32 | +0.30→+0.38 | 35% | 45%→34% | GSK.L, MRK, PG, AZN.L, PFE, NOVN.SW, ABT, DHR, 4502.T, BMY |
| RACE.MI | tune | 0.00→0.40 | 0.00→0.40 | +0.28→+0.98 | +2.72→+1.22 | +1.52→+0.88 | 34% | 10%→24% | MARUTI.NS, GM, 005380.KS, 1913.HK, FWONA, MONC.MI, CCL, MC.PA, 7203.T, CFR.SW |
| P911.DE | tune | 0.30→0.30 | 0.23→0.23 | –→+0.11 | +0.78→+0.30 | +1.38→+1.31 | 14% | 10%→10% | VOW.DE, MBG.DE, BMW.DE, GM, PAH3.DE, 7269.T, 005380.KS, CON.DE, M&M.NS, 6902.T |
| MC.PA | tune | –→– | –→– | -0.62→-0.61 | -0.13→-0.37 | -0.26→-0.26 | 25% | 23%→22% | CDI.PA, OR.PA, CFR.SW, RL, ULVR.L, PG, NESN.SW, KER.PA, LISN.SW, RMS.PA |
| NESN.SW | holdout | 0.20→0.20 | 0.06→0.06 | -0.08→+0.16 | -0.85→-0.03 | -0.07→-0.05 | 19% | 33%→21% | PEP, BN.PA, NESTLEIND.NS, MDLZ, LISN.SW, ULVR.L, KHC, HSY, SBUX, OR.PA |
| ULVR.L | tune | 0.80→0.80 | 0.47→0.47 | -0.31→-0.28 | -0.27→-0.27 | -0.30→-0.30 | 21% | 22%→23% | HINDUNILVR.NS, CL, KMB, PG, RKT.L, OR.PA, NESN.SW, HEN.DE, CDI.PA, CHD |
| ASML.AS | tune | 0.40→0.50 | 0.20→0.25 | +0.17→+0.24 | +0.04→+0.34 | +0.13→+0.20 | 41% | 42%→33% | LRCX, KLAC, AMAT, 8035.T, 3711.TW, INTC, NXPI, 0981.HK, AMD, MRVL |
| SAP.DE | tune | 0.30→0.40 | 0.16→0.21 | -0.28→+0.37 | -0.33→+0.17 | +0.32→+0.30 | 31% | 31%→31% | IBM, DTE.DE, CRM, DSY.PA, TCS.NS, INTC, ORCL, INTU, ADP, DB1.DE |
| SIE.DE | tune | –→– | –→– | -0.11→-0.07 | -0.61→+0.05 | +0.11→+0.12 | 16% | 20%→16% | ENR.DE, ABBN.SW, CAT, SU.PA, 6501.T, RR.L, VOLV-A.ST, CMI, DELTA.BK, SCHN.SW |
| NOVO-B.CO | holdout | 0.60→0.40 | 0.67→0.44 | -0.62→-0.54 | -0.35→-0.10 | -0.26→-0.22 | 54% | 43%→39% | NOVN.SW, MRK, AMGN, PFE, BAYN.DE, SAN.PA, RO.SW, MRK.DE, 4502.T, 207940.KS |
| SHEL.L | tune | 0.40→0.40 | 1.00→1.00 | -0.26→-0.31 | -0.34→-0.25 | -0.25→-0.18 | 21% | 20%→19% | BP.L, TTE.PA, CVX, 0857.HK, XOM, VLO, RELIANCE.NS, ENB.TO, REP.MC, IMO.TO |
| BHP.AX | tune | 0.40→0.60 | 0.44→0.67 | -0.23→-0.06 | -0.03→-0.02 | +0.19→-0.04 | 51% | 48%→53% | RIO.L, TECK-A.TO, SCCO, GMEXICOB.MX, ANTO.L, FMG.AX, NEM, WMB, AAL.L, 2899.HK |
| CBA.AX | holdout | 0.00→0.30 | 0.00→0.43 | –→– | +1.53→+0.68 | +1.07→+0.57 | – | –→– | NAB.AX, TD.TO, WBC.AX, BNS.TO, HSBA.L, RY.TO, ANZ.AX, D05.SI, SAN.MC, SBIN.NS |
| 7974.T | tune | –→– | –→– | –→– | +0.31→+0.23 | +0.42→+0.22 | 21% | 23%→22% | 9766.T, 9684.T, 3659.T, DIS, GME, 9999.HK, 6758.T, CMCSA, LSCC, 9602.T |
| 6758.T | tune | –→– | –→– | -0.75→-0.49 | -0.33→-0.39 | -0.17→+0.04 | 18% | 14%→17% | 7832.T, DIS, 7974.T, UMG.AS, 9984.T, 8058.T, DELTA.BK, 4901.T, CMCSA, 0300.HK |
| 0700.HK | tune | –→– | –→– | +0.10→-0.10 | +0.25→+0.35 | -0.46→-0.32 | 37% | 34%→34% | 9999.HK, 9988.HK, T, TMUS, DTE.DE, 600941.SS, ASML.AS, Z74.SI, INTC, 1810.HK |
| 6723.T | holdout | 0.20→0.10 | 0.13→0.07 | -1.29→-1.07 | -0.80→-0.30 | -0.66→-0.51 | 30% | 33%→30% | STM, ON, 6981.T, IFX.DE, MTSI, 3189.TW, 6954.T, 2327.TW, 4062.T, NXPI |

## What the data-hygiene and size-floor changes moved

First Step 2 run → this run (same weights, same market data). Mean P@10 0.39 → 0.40,
mean R@10 0.34 → 0.35 over the 25 companies with a reference. Only the companies
whose top 10 changed are listed.

| Ticker | P@10 | R@10 | EV/EBITDA lr | peers | Left the top 10 | Entered |
|---|---|---|---|---|---|---|
| AAPL | 0.40→0.50 | 0.29→0.36 | +0.52→+0.87 | 10→10 | META, SPCX, NVDA, V, ASML.AS, MA | INTC, T, CSCO, NFLX, ADBE, VZ |
| NVDA | 0.30→0.30 | 0.21→0.21 | -0.43→-0.05 | 10→10 | MA.NE, ASML.AS, 688825.SS, CSCO, PLTR | INTC, MA, 688256.SS, DELL, 0981.HK |
| MSFT | 0.83→0.90 | 0.38→0.69 | -0.38→-0.05 | 6→10 | CSCO, AMD | ORCL, IBM, CRM, INTC, ADBE, NDAQ |
| V | 0.50→0.50 | 0.24→0.24 | +0.11→+0.27 | 10→10 | 0939.HK | NVDA |
| JPM | 0.40→0.40 | 0.67→0.67 | –→– | 10→10 | 1398.HK | BNY |
| TSLA | –→– | –→– | +2.05→+1.81 | 10→10 | SIE.DE, 3750.HK, ABBN.SW, DIS, RR.L, T, SAF.PA | GM, 005380.KS, 1211.HK, 0300.HK, CVNA, PWR, UPS |
| BRK-B | –→– | –→– | –→– | 10→10 | JPM, BAC, APH, MS, BLK | MFC.TO, MRSH, ALL, BN.TO, TRV |
| XOM | 0.40→0.40 | 1.00→1.00 | +0.46→+0.46 | 10→10 | XOM.TO, ENB.TO | IMO.TO, PSX |
| RACE.MI | 0.40→0.40 | 0.40→0.40 | +0.54→+0.98 | 10→10 | H1TH34.SA | CCL |
| BHP.AX | 0.60→0.60 | 0.67→0.67 | -0.03→-0.06 | 10→10 | ABR0.DE | 2899.HK |
