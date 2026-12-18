"""
STEP 4: REPORT. Turn analysis results into charts (PNG) and a plain-English findings file (Markdown).
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

BLUE, ORANGE, AQUA, GREY = "#257de0", "#f47230", "#00b894", "#8a8a8a"
plt.rcParams.update({
    "figure.figsize": (10, 4), "figure.dpi": 120, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.8, "lines.linewidth": 1.6,
    "font.size": 10, "axes.titleweight": "bold", "legend.frameon": False,
})


def _save(fig, out, name):
    fig.tight_layout(); fig.savefig(out / name); plt.close(fig)
    return name


def pct(x, d=1):
    return f"{x*100:.{d}f}%"


def history_report(out_dir, meta, vrp, pcr, mp, strad, q, fwd, symbol):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    vrp_df, vrp_s, vrp_year = vrp
    pcr_df, pcr_s = pcr
    mp_df, mp_s = mp
    st_df, st_s = strad
    charts = {}

    # 1. implied vs realised
    fig, ax = plt.subplots()
    ax.plot(vrp_df.index, vrp_df.iv30 * 100, color=BLUE, label="30-day implied vol (known in advance)")
    ax.plot(vrp_df.index, vrp_df.rv_next * 100, color=ORANGE, label="volatility that actually followed")
    ax.set(title=f"{symbol}: what options charged vs what the market delivered", ylabel="% per year")
    ax.legend(loc="upper right"); charts["vrp"] = _save(fig, out, "1_implied_vs_realised.png")

    # 2. straddle backtest
    fig, ax = plt.subplots()
    ax.plot(st_df.index, st_df.pnl_naked.cumsum(), color=BLUE, label="sell straddle, no hedge")
    ax.plot(st_df.index, st_df.pnl_hedged.fillna(0).cumsum(), color=ORANGE, label="sell straddle, delta-hedged daily")
    ax.axhline(0, color=GREY, lw=1)
    ax.set(title=f"Selling the ATM straddle before every {symbol} expiry: cumulative P&L",
           ylabel="index points (x lot size = Rs)")
    ax.legend(loc="upper left"); charts["straddle"] = _save(fig, out, "2_straddle_backtest.png")

    # 3. PCR
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.scatter(pcr_df.pcr, pcr_df.fwd_ret * 100, s=8, color=BLUE, alpha=0.5)
    ax.set(title="Put-call ratio vs next 5-day return", xlabel="PCR (open interest)", ylabel="next 5-day return, %")
    charts["pcr"] = _save(fig, out, "3_pcr_test.png")

    # 4. max pain
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.scatter(mp_df.err_forward * 100, mp_df.err_max_pain * 100, s=10, color=BLUE, alpha=0.7)
    m = max(mp_df.err_forward.max(), mp_df.err_max_pain.max()) * 100
    ax.plot([0, m], [0, m], color=GREY, lw=1, ls="--")
    ax.text(m * 0.98, m * 0.9, "max pain worse (above line)", ha="right", color=GREY, fontsize=8)
    ax.text(m * 0.98, m * 0.05, "max pain better (below line)", ha="right", color=GREY, fontsize=8)
    ax.set(title="Error forecasting expiry price, 5 days ahead", xlabel="forward's error, %", ylabel="max pain's error, %")
    charts["maxpain"] = _save(fig, out, "4_max_pain_test.png")

    # 5. one day's smile (most recent date with >= 2 expiries)
    last = q.TIMESTAMP.max(); d = q[q.TIMESTAMP == last]
    fig, ax = plt.subplots()
    for e, c in zip(sorted(d.EXPIRY_DT.unique())[:3], [BLUE, ORANGE, AQUA]):
        s = d[d.EXPIRY_DT == e].sort_values("k")
        ax.plot(s.STRIKE_PR, s.iv * 100, "o-", ms=3, color=c, label=f"expiry {pd.Timestamp(e):%d %b %Y}")
    ax.set(title=f"{symbol} volatility smile on {last:%d %b %Y}", xlabel="strike", ylabel="implied vol, %")
    ax.legend(); charts["smile"] = _save(fig, out, "5_smile_latest_day.png")

    n, h = st_s["naked"], st_s["hedged"]
    findings = f"""# {symbol} options: findings

Data: NSE F&O bhavcopy, {meta['start']} to {meta['end']}, {meta['days']} trading days
(sources used: {', '.join(f'{k} {v} days' for k, v in meta['sources'].items())}).
Clean implied-vol points: {len(q):,}. All P&L is per 1 unit of the index, before trading costs.

## 1. Options are priced above the volatility that follows
30-day implied vol averaged **{pct(vrp_s['mean_iv30'])}**; the volatility over the following month averaged
**{pct(vrp_s['mean_rv_next'])}**. Implied was higher on **{pct(vrp_s['share_iv_higher'], 0)}** of {vrp_s['days']} days
(average gap {vrp_s['mean_gap']*100:.1f} vol points). Implied vol still tracked what followed (correlation {vrp_s['corr']:.2f}).
This gap is the *variance risk premium*: option sellers are paid for carrying crash risk.

By year:

{vrp_year.to_markdown(floatfmt=".3f")}

![]({charts['vrp']})

## 2. Selling the straddle: does the premium survive as a trade?
Sell the at-the-money call + put {meta['days_before']} trading days before each expiry, hold to expiry.

| | no hedge | delta-hedged daily |
|---|---|---|
| trades | {n['trades']} | {h['trades']} |
| average P&L, index points | {n['mean_pts']:.1f} | {h['mean_pts']:.1f} |
| average P&L, % of premium collected | {pct(n['mean_pct_of_premium'])} | {pct(h['mean_pct_of_premium'])} |
| win rate | {pct(n['win_rate'], 0)} | {pct(h['win_rate'], 0)} |
| worst trade, points | {n['worst_pts']:.0f} | {h['worst_pts']:.0f} |
| best trade, points | {n['best_pts']:.0f} | {h['best_pts']:.0f} |
| t-statistic of the mean | {n['t_stat']:.2f} | {h['t_stat']:.2f} |

A t-statistic above about 2 means the average is unlikely to be luck. Costs (brokerage, STT, slippage of a few
points per round trip) come out of every trade, so compare the average P&L with a realistic cost before calling it profitable.

![]({charts['straddle']})

## 3. The put-call ratio does not predict next week's return
Correlation between PCR and the next 5-day return: **{pcr_s['corr']:.3f}** over {pcr_s['days']} days.
With overlapping 5-day windows, anything inside +/-{pcr_s['noise_band']:.2f} is indistinguishable from noise.

![]({charts['pcr']})

## 4. Max pain is no better than the forward at forecasting expiry
Across {mp_s['expiries']} expiries, 5 trading days ahead: average error **{pct(mp_s['mae_max_pain'], 2)}** for max pain vs
**{pct(mp_s['mae_forward'], 2)}** for the forward. Max pain was closer on {pct(mp_s['max_pain_wins'], 0)} of expiries.

![]({charts['maxpain']})

## 5. The smile
Lower strikes (puts) carry higher implied vol than higher strikes (calls): the market prices crashes as more likely
than rallies of the same size. Nearer expiries have steeper smiles.

![]({charts['smile']})
"""
    (out / "findings.md").write_text(findings, encoding="utf-8")
    st_df.to_csv(out / "straddle_trades.csv")
    summary = {"meta": meta, "vrp": vrp_s, "pcr": pcr_s, "max_pain": mp_s, "straddle": st_s}
    (out / "results.json").write_text(json.dumps(summary, indent=2, default=float), encoding="utf-8")
    return out / "findings.md"


def live_report(out_dir, chain, summ, symbol, spot, ts):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    near = summ.iloc[0]
    g = chain[chain.EXPIRY_DT.dt.date == near.expiry]
    prof = g.pivot_table(index="STRIKE_PR", columns="OPTION_TYP", values="OPEN_INT").fillna(0)
    prof = prof[(prof.index > near.forward * 0.95) & (prof.index < near.forward * 1.05)]
    fig, ax = plt.subplots()
    w = (prof.index[1] - prof.index[0]) * 0.4 if len(prof) > 1 else 10
    ax.bar(prof.index - w / 2, prof.get("CE", 0), width=w, color=BLUE, label="call OI")
    ax.bar(prof.index + w / 2, prof.get("PE", 0), width=w, color=ORANGE, label="put OI")
    ax.axvline(spot, color=GREY, ls="--", lw=1); ax.axvline(near.max_pain, color=AQUA, lw=1.5)
    ax.set(title=f"{symbol} open interest by strike, expiry {near.expiry}  (dashed = spot, green = max pain)",
           xlabel="strike", ylabel="open interest")
    ax.legend(); _save(fig, out, "live_oi_profile.png")
    s = summ.copy()
    for c in ["atm_iv", "expected_move_pct"]:
        s[c] = (s[c] * 100).round(2)
    text = f"""# {symbol} live option chain: {ts}

Spot {spot:,.2f}. The nearest expiry ({near.expiry}) prices a move of about **+/-{near.expected_move_pct*100:.1f}%**
(straddle {near.straddle:.0f} points) by expiry, at {near.atm_iv*100:.1f}% implied vol. PCR {near.pcr_oi:.2f};
largest call OI at {near.call_wall:,.0f}, largest put OI at {near.put_wall:,.0f}, max pain {near.max_pain:,.0f}.

{s.to_markdown(index=False, floatfmt=".2f")}

![](live_oi_profile.png)
"""
    (out / "live_snapshot.md").write_text(text, encoding="utf-8")
    return out / "live_snapshot.md"
