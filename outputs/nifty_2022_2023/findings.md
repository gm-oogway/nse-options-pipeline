# NIFTY options: findings

Data: NSE F&O bhavcopy, 2022-01-03 to 2023-12-29, 493 trading days
(sources used: mirror 493 days).
Clean implied-vol points: 169,735. All P&L is per 1 unit of the index, before trading costs.

## 1. Options are priced above the volatility that follows
30-day implied vol averaged **14.8%**; the volatility over the following month averaged
**13.0%**. Implied was higher on **73%** of 471 days
(average gap 1.8 vol points). Implied vol still tracked what followed (correlation 0.72).
This gap is the *variance risk premium*: option sellers are paid for carrying crash risk.

By year:

|      |   iv30 |   rv_next |   share_iv_higher |
|-----:|-------:|----------:|------------------:|
| 2022 |  0.181 |     0.166 |             0.656 |
| 2023 |  0.111 |     0.090 |             0.812 |

![](1_implied_vs_realised.png)

## 2. Selling the straddle: does the premium survive as a trade?
Sell the at-the-money call + put 5 trading days before each expiry, hold to expiry.

| | no hedge | delta-hedged daily |
|---|---|---|
| trades | 102 | 102 |
| average P&L, index points | -29.9 | 14.2 |
| average P&L, % of premium collected | -13.5% | 4.9% |
| win rate | 50% | 60% |
| worst trade, points | -771 | -379 |
| best trade, points | 441 | 218 |
| t-statistic of the mean | -1.36 | 1.53 |

A t-statistic above about 2 means the average is unlikely to be luck. Costs (brokerage, STT, slippage of a few
points per round trip) come out of every trade, so compare the average P&L with a realistic cost before calling it profitable.

![](2_straddle_backtest.png)

## 3. The put-call ratio does not predict next week's return
Correlation between PCR and the next 5-day return: **0.033** over 487 days.
With overlapping 5-day windows, anything inside +/-0.20 is indistinguishable from noise.

![](3_pcr_test.png)

## 4. Max pain is no better than the forward at forecasting expiry
Across 102 expiries, 5 trading days ahead: average error **1.77%** for max pain vs
**1.75%** for the forward. Max pain was closer on 44% of expiries.

![](4_max_pain_test.png)

## 5. The smile
Lower strikes (puts) carry higher implied vol than higher strikes (calls): the market prices crashes as more likely
than rallies of the same size. Nearer expiries have steeper smiles.

![](5_smile_latest_day.png)
