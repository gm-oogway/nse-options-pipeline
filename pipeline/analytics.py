"""
STEPS 2-3: CLEAN and ANALYSE.

Every function here takes plain DataFrames in the standard bhavcopy columns
(see fetch.COLS) and returns numbers or DataFrames. No downloading, no plotting.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import norm

R = 0.065   # flat risk-free rate. With Black-76 on an implied forward it only discounts, so its effect is tiny.


# ============================================================================
# Option maths
# ============================================================================
def black76(F, K, T, sigma, is_call, r=R):
    """Price of a European option on a forward F (NIFTY options are European)."""
    sd = sigma * np.sqrt(T)
    d1 = (np.log(F / K) + 0.5 * sd**2) / sd
    d2 = d1 - sd
    df = np.exp(-r * T)
    return np.where(is_call, df * (F * norm.cdf(d1) - K * norm.cdf(d2)),
                    df * (K * norm.cdf(-d2) - F * norm.cdf(-d1)))


def implied_vol(price, F, K, T, is_call, iters=60):
    """The sigma that makes Black-76 match the market price. Vectorised bisection: slow-ish but never fails."""
    price, F, K, T, is_call = map(np.asarray, (price, F, K, T, is_call))
    lo, hi = np.full(price.shape, 0.01), np.full(price.shape, 3.0)
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        high = black76(F, K, T, mid, is_call) > price
        hi, lo = np.where(high, mid, hi), np.where(high, lo, mid)
    iv = 0.5 * (lo + hi)
    return np.where((iv < 0.011) | (iv > 2.99), np.nan, iv)


def straddle_delta(F, K, T, sigma, r=R):
    d1 = (np.log(F / K) + 0.5 * sigma**2 * T) / (sigma * np.sqrt(T))
    return np.exp(-r * T) * (2 * norm.cdf(d1) - 1)


# ============================================================================
# Cleaning: forwards, the IV panel, the underlying
# ============================================================================
def parity_forward(opt, price_col="CLOSE", min_volume=1):
    """Forward price per (date, expiry) from put-call parity at the strike where call and put
    prices are closest: C - P = e^{-rT} (F - K). Uses only strikes where both legs traded."""
    traded = opt[opt.CONTRACTS >= min_volume]
    p = traded.pivot_table(index=["TIMESTAMP", "EXPIRY_DT", "STRIKE_PR"], columns="OPTION_TYP",
                           values=price_col, observed=True)
    p = p.dropna(subset=[c for c in ("CE", "PE") if c in p.columns])
    p["gap"] = (p.CE - p.PE).abs()
    atm = p.loc[p.groupby(level=[0, 1]).gap.idxmin()].reset_index()
    T = (atm.EXPIRY_DT - atm.TIMESTAMP).dt.days / 365.0
    atm["F"] = atm.STRIKE_PR + (atm.CE - atm.PE) * np.exp(R * T)
    return atm.set_index(["TIMESTAMP", "EXPIRY_DT"])[["F", "STRIKE_PR", "CE", "PE"]]


def build_panel(raw, symbol="NIFTY", min_contracts=50, max_days=120):
    """Split raw bhavcopy into options / futures for one symbol, and build the clean IV panel."""
    opt = raw[(raw.SYMBOL == symbol) & (raw.INSTRUMENT == "OPTIDX")].copy()
    fut = raw[(raw.SYMBOL == symbol) & (raw.INSTRUMENT == "FUTIDX")].copy()
    live = opt[opt.TIMESTAMP < opt.EXPIRY_DT]
    fwd = parity_forward(live)
    o = live.join(fwd.F, on=["TIMESTAMP", "EXPIRY_DT"]).dropna(subset=["F"])
    o["tau"] = (o.EXPIRY_DT - o.TIMESTAMP).dt.days / 365.0
    o["k"] = np.log(o.STRIKE_PR / o.F)
    o["is_call"] = o.OPTION_TYP.astype(str).eq("CE")
    otm = (o.is_call & (o.k >= 0)) | (~o.is_call & (o.k < 0))      # OTM options are the liquid side
    q = o[otm & (o.CONTRACTS >= min_contracts) & (o.CLOSE >= 0.5) & (o.k.abs() < 0.25)
          & (o.tau <= max_days / 365)].copy()
    q["iv"] = implied_vol(q.CLOSE.values, q.F.values, q.STRIKE_PR.values, q.tau.values, q.is_call.values)
    return opt, fut, fwd, q.dropna(subset=["iv"])


def futures_returns(fut):
    """Daily log returns of the index, measured on the SAME futures contract each day (no fake roll jumps)."""
    px = fut.pivot_table(index="TIMESTAMP", columns="EXPIRY_DT", values="CLOSE")
    rets = {}
    for d0, d1 in zip(px.index[:-1], px.index[1:]):
        ok = [e for e in px.columns if e > d1 and px.loc[d0, e] > 0 and px.loc[d1, e] > 0]
        if ok:
            e = min(ok)
            rets[d1] = np.log(px.loc[d1, e] / px.loc[d0, e])
    return pd.Series(rets, name="ret").sort_index()


def realised_vol(ret, window=21, forward=False):
    if forward:   # volatility over the NEXT `window` days (what an option bought today lives through)
        return ret[::-1].rolling(window).std()[::-1].shift(-1) * np.sqrt(252)
    return ret.rolling(window).std() * np.sqrt(252)


# ============================================================================
# Smile slices and constant-maturity series
# ============================================================================
def iv_at(q, k_target=0.0):
    """IV at log-moneyness k_target for every (date, expiry), interpolating each day's smile."""
    out = {}
    for (t, e), s in q.groupby(["TIMESTAMP", "EXPIRY_DT"], observed=True):
        if len(s) >= 4 and s.k.min() <= k_target <= s.k.max():
            s = s.sort_values("k")
            out[(t, e)] = np.interp(k_target, s.k.values, s.iv.values)
    res = pd.Series(out, dtype=float); res.index.names = ["TIMESTAMP", "EXPIRY_DT"]
    return res


def constant_maturity(iv_per_exp, days=30):
    """Interpolate total variance (sigma^2 T) between the two expiries around `days`. Same idea as India VIX."""
    out = {}
    for t, s in iv_per_exp.groupby(level=0):
        s = s.droplevel(0)
        dd = np.array([(e - t).days for e in s.index]); v = s.values
        lo, hi = dd[dd <= days], dd[dd > days]
        if len(lo) == 0 or len(hi) == 0:
            continue
        i, j = np.where(dd == lo.max())[0][0], np.where(dd == hi.min())[0][0]
        w1, w2 = v[i]**2 * dd[i], v[j]**2 * dd[j]
        out[t] = np.sqrt((w1 + (w2 - w1) * (days - dd[i]) / (dd[j] - dd[i])) / days)
    return pd.Series(out, dtype=float).sort_index()


# ============================================================================
# Analyses that produce RESULTS
# ============================================================================
def vrp_study(iv30, ret):
    """Is implied vol an over-estimate of the volatility that follows? (the variance risk premium)"""
    df = pd.DataFrame({"iv30": iv30, "rv_next": realised_vol(ret, forward=True)}).dropna()
    gap = df.iv30 - df.rv_next
    by_year = df.assign(gap=gap).groupby(df.index.year).agg(iv30=("iv30", "mean"), rv_next=("rv_next", "mean"),
                                                            share_iv_higher=("gap", lambda g: (g > 0).mean()))
    return df, {"days": len(df), "mean_iv30": df.iv30.mean(), "mean_rv_next": df.rv_next.mean(),
                "mean_gap": gap.mean(), "share_iv_higher": (gap > 0).mean(),
                "corr": df.iv30.corr(df.rv_next)}, by_year


def pcr_study(opt, ret, horizon=5):
    """Does the put-call ratio predict the next `horizon` days' return?"""
    live = opt[opt.TIMESTAMP < opt.EXPIRY_DT]
    by = live.groupby(["TIMESTAMP", "OPTION_TYP"], observed=True).OPEN_INT.sum().unstack()
    pcr = (by["PE"] / by["CE"]).rename("pcr")
    fwd_ret = ret[::-1].rolling(horizon).sum()[::-1].shift(-1).rename("fwd_ret")
    df = pd.concat([pcr, fwd_ret], axis=1).dropna()
    n_indep = len(df) / horizon
    return df, {"days": len(df), "corr": df.pcr.corr(df.fwd_ret), "noise_band": 2 / np.sqrt(n_indep)}


def max_pain(chain):
    ce = chain[chain.OPTION_TYP == "CE"].groupby("STRIKE_PR").OPEN_INT.sum()
    pe = chain[chain.OPTION_TYP == "PE"].groupby("STRIKE_PR").OPEN_INT.sum()
    K = np.union1d(ce.index, pe.index)
    ce, pe = ce.reindex(K, fill_value=0).values, pe.reindex(K, fill_value=0).values
    pay = [(ce * np.maximum(S - K, 0)).sum() + (pe * np.maximum(K - S, 0)).sum() for S in K]
    return float(K[int(np.argmin(pay))])


def expiry_settlements(opt):
    """Final settlement of each expiry, from put-call parity on expiry day (call - put = S - K)."""
    ed = opt[(opt.TIMESTAMP == opt.EXPIRY_DT) & (opt.CONTRACTS > 0)]
    p = ed.pivot_table(index=["EXPIRY_DT", "STRIKE_PR"], columns="OPTION_TYP", values="CLOSE", observed=True).dropna()
    p["gap"] = (p.CE - p.PE).abs()
    s = p.loc[p.groupby(level=0).gap.idxmin()].reset_index().set_index("EXPIRY_DT")
    return (s.STRIKE_PR + s.CE - s.PE).rename("settle")


def max_pain_study(opt, fwd, days_before=5):
    """Is max pain a better forecast of the expiry price than the market's own forward?"""
    settle = expiry_settlements(opt)
    tdays = np.array(sorted(opt.TIMESTAMP.unique()))
    rows = []
    for e, S in settle.items():
        i = np.searchsorted(tdays, e)
        if i < days_before:
            continue
        t = pd.Timestamp(tdays[i - days_before])
        ch = opt[(opt.TIMESTAMP == t) & (opt.EXPIRY_DT == e)]
        if (t, e) in fwd.index and ch.OPEN_INT.sum() > 0:
            rows.append({"expiry": e, "forward": fwd.loc[(t, e), "F"], "max_pain": max_pain(ch), "settle": S})
    df = pd.DataFrame(rows)
    df["err_forward"] = (df.settle / df.forward - 1).abs()
    df["err_max_pain"] = (df.settle / df.max_pain - 1).abs()
    return df, {"expiries": len(df), "mae_forward": df.err_forward.mean(), "mae_max_pain": df.err_max_pain.mean(),
                "max_pain_wins": (df.err_max_pain < df.err_forward).mean()}


def straddle_backtest(opt, fwd, days_before=5):
    """Sell the at-the-money straddle (1 call + 1 put, same strike) `days_before` trading days before
    each expiry, hold to expiry. Two versions:
      * naked: keep the premium, pay |S_T - K| at expiry
      * delta-hedged: also trade the forward each day to cancel the straddle's delta, so the P&L
        measures implied vs realised volatility rather than market direction.
    Results are per 1 unit of the index (multiply by lot size for rupees), before costs."""
    settle = expiry_settlements(opt)
    tdays = np.array(sorted(opt.TIMESTAMP.unique()))
    F_by = fwd.F
    rows = []
    for e, S_T in settle.items():
        i = np.searchsorted(tdays, e)
        if i < days_before:
            continue
        path = [pd.Timestamp(x) for x in tdays[i - days_before:i]]       # entry day ... day before expiry
        t0 = path[0]
        if (t0, e) not in fwd.index:
            continue
        F0 = F_by.loc[(t0, e)]
        ch = opt[(opt.TIMESTAMP == t0) & (opt.EXPIRY_DT == e) & (opt.CONTRACTS > 0)]
        p = ch.pivot_table(index="STRIKE_PR", columns="OPTION_TYP", values="CLOSE", observed=True).dropna()
        if p.empty:
            continue
        K = p.index[np.argmin(np.abs(p.index - F0))]
        prem = p.loc[K, "CE"] + p.loc[K, "PE"]
        T0 = (e - t0).days / 365
        sigma = _straddle_iv(prem, F0, K, T0)               # the one vol that prices the straddle
        naked = prem - abs(S_T - K)
        # daily delta hedge with the expiry's own forward
        Fs = [F_by.get((t, e), np.nan) for t in path] + [S_T]
        if np.isnan(Fs).any():
            hedge = np.nan
        else:
            hedge = 0.0
            for j, t in enumerate(path):
                T = (e - t).days / 365
                hedge += straddle_delta(Fs[j], K, T, sigma) * (Fs[j + 1] - Fs[j])   # short straddle -> long delta
        realised = np.std(np.diff(np.log(Fs)), ddof=0) * np.sqrt(252) if len(Fs) > 2 else np.nan
        rows.append({"expiry": e, "entry": t0, "strike": K, "forward": F0, "premium": prem, "settle": S_T,
                     "entry_iv": sigma, "realised_vol": realised,
                     "pnl_naked": naked, "pnl_hedged": naked + hedge if not np.isnan(hedge) else np.nan})
    df = pd.DataFrame(rows).set_index("expiry")
    def summ(x):
        x = x.dropna()
        return {"trades": len(x), "mean_pts": x.mean(), "win_rate": (x > 0).mean(), "worst_pts": x.min(),
                "best_pts": x.max(), "total_pts": x.sum(),
                "mean_pct_of_premium": (x / df.premium.reindex(x.index)).mean(),
                "t_stat": x.mean() / (x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 2 else np.nan}
    return df, {"naked": summ(df.pnl_naked), "hedged": summ(df.pnl_hedged)}


def _straddle_iv(prem, F, K, T):
    lo, hi = 0.01, 3.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        v = black76(F, K, T, mid, True) + black76(F, K, T, mid, False)
        lo, hi = (lo, mid) if v > prem else (mid, hi)
    return 0.5 * (lo + hi)


# ============================================================================
# Live option-chain snapshot
# ============================================================================
def snapshot_summary(chain, spot, asof):
    """Key numbers per expiry from one live option-chain snapshot."""
    c = chain.copy()
    c["MID"] = np.where((c.BID > 0) & (c.ASK > 0), (c.BID + c.ASK) / 2, c.LTP)
    asof = pd.Timestamp(asof)
    out = []
    for e, g in c.groupby("EXPIRY_DT"):
        T = max((e - asof).total_seconds() / (365 * 86400), 1 / 365 / 4)
        p = g.pivot_table(index="STRIKE_PR", columns="OPTION_TYP", values="MID").dropna()
        p = p[(p.CE > 0) & (p.PE > 0)]
        if p.empty:
            continue
        K = p.index[np.argmin((p.CE - p.PE).abs().values)]
        F = K + (p.loc[K, "CE"] - p.loc[K, "PE"]) * np.exp(R * T)
        straddle = p.loc[K, "CE"] + p.loc[K, "PE"]
        oi = g.groupby("OPTION_TYP").OPEN_INT.sum()
        calls, puts = g[g.OPTION_TYP == "CE"], g[g.OPTION_TYP == "PE"]
        out.append({"expiry": e.date(), "days": round(T * 365, 1), "forward": F, "atm_strike": K,
                    "atm_iv": _straddle_iv(straddle, F, K, T), "straddle": straddle,
                    "expected_move_pct": straddle / F,      # rough 1-sd-ish move priced in until expiry
                    "pcr_oi": oi.get("PE", np.nan) / oi.get("CE", np.nan),
                    "max_pain": max_pain(g.assign(OPEN_INT=g.OPEN_INT.fillna(0))),
                    "call_wall": calls.loc[calls.OPEN_INT.idxmax(), "STRIKE_PR"] if len(calls) else np.nan,
                    "put_wall": puts.loc[puts.OPEN_INT.idxmax(), "STRIKE_PR"] if len(puts) else np.nan})
    return pd.DataFrame(out)
