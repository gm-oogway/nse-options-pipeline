# NIFTY options: findings

Data: NSE F&O bhavcopy, 2024-07-08 to 2026-12-17, 605 trading days
(sources used: nse_udiff 605 days).
Clean implied-vol points: 139,075. All P&L is per 1 unit of the index, before trading costs.

## 1. Options are priced above the volatility that follows
30-day implied vol averaged **13.1%**; the volatility over the following month averaged
**12.5%**. Implied was higher on **65%** of 582 days
(average gap 0.6 vol points). Implied vol still tracked what followed (correlation 0.54).
This gap is the *variance risk premium*: option sellers are paid for carrying crash risk.

By year:

|      |   iv30 |   rv_next |   share_iv_higher |
|-----:|-------:|----------:|------------------:|
| 2024 |  0.130 |     0.124 |             0.583 |
| 2025 |  0.123 |     0.109 |             0.806 |
| 2026 |  0.139 |     0.144 |             0.512 |

![](1_implied_vs_realised.png)

## 2. Selling the straddle: does the premium survive as a trade?
Sell the at-the-money call + put 5 trading days before each expiry, hold to expiry.

| | no hedge | delta-hedged daily |
|---|---|---|
| trades | 127 | 127 |
| average P&L, index points | -26.5 | 14.9 |
| average P&L, % of premium collected | -9.0% | 3.6% |
| win rate | 48% | 59% |
| worst trade, points | -1315 | -487 |
| best trade, points | 680 | 550 |
| t-statistic of the mean | -1.06 | 1.04 |

A t-statistic above about 2 means the average is unlikely to be luck. Costs (brokerage, STT, slippage of a few
points per round trip) come out of every trade, so compare the average P&L with a realistic cost before calling it profitable.

![](2_straddle_backtest.png)

## 3. The put-call ratio does not predict next week's return
Correlation between PCR and the next 5-day return: **0.089** over 599 days.
With overlapping 5-day windows, anything inside +/-0.18 is indistinguishable from noise.

![](3_pcr_test.png)

## 4. Max pain is no better than the forward at forecasting expiry
Across 127 expiries, 5 trading days ahead: average error **1.67%** for max pain vs
**1.59%** for the forward. Max pain was closer on 46% of expiries.

![](4_max_pain_test.png)

## 5. The smile
Lower strikes (puts) carry higher implied vol than higher strikes (calls): the market prices crashes as more likely
than rallies of the same size. Nearer expiries have steeper smiles.

![](5_smile_latest_day.png)
