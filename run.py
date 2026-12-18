"""
NSE options pipeline:  FETCH -> CLEAN -> ANALYSE -> REPORT

  python run.py history --start 2024-01-01 --end 2025-12-31      # years of daily data, full study
  python run.py live --symbol NIFTY                               # today's option chain snapshot

Outputs land in outputs/<run name>/ : findings.md (read this first), charts, CSV/JSON of the numbers.
"""
import argparse
from datetime import date, datetime
from pathlib import Path

from pipeline import analytics as A
from pipeline import report
from pipeline.fetch import Fetcher


def history(a):
    f = Fetcher(cache_dir=a.cache, pause=a.pause)
    sources = tuple(a.sources.split(","))
    print(f"[1/4] FETCH  {a.start} to {a.end}  (sources tried in order: {sources})")
    raw = f.bhavcopy_range(date.fromisoformat(a.start), date.fromisoformat(a.end), (a.symbol,), sources)
    print(f"       {len(raw):,} rows, {raw.TIMESTAMP.nunique()} days, sources used: {raw.attrs['sources']}")

    print("[2/4] CLEAN  forwards from put-call parity, implied vols, roll-free returns")
    opt, fut, fwd, q = A.build_panel(raw, a.symbol)
    ret = A.futures_returns(fut)
    print(f"       {len(q):,} clean implied-vol points, {len(ret)} daily returns")

    print("[3/4] ANALYSE")
    iv30 = A.constant_maturity(A.iv_at(q, 0.0), 30)
    vrp = A.vrp_study(iv30, ret)
    pcr = A.pcr_study(opt, ret)
    mp = A.max_pain_study(opt, fwd)
    strad = A.straddle_backtest(opt, fwd, a.days_before)

    print("[4/4] REPORT")
    out = Path("outputs") / (a.name or f"history_{a.symbol}_{a.start}_{a.end}")
    meta = {"symbol": a.symbol, "start": str(raw.TIMESTAMP.min().date()), "end": str(raw.TIMESTAMP.max().date()),
            "days": int(raw.TIMESTAMP.nunique()), "sources": raw.attrs["sources"], "days_before": a.days_before}
    path = report.history_report(out, meta, vrp, pcr, mp, strad, q, fwd, a.symbol)
    print(f"\nDone. Read {path}")


def live(a):
    f = Fetcher(cache_dir=a.cache, pause=a.pause)
    print(f"[1/3] FETCH  live option chain for {a.symbol}")
    chain = f.option_chain(a.symbol)
    spot, ts = chain.attrs["spot"], chain.attrs["timestamp"]
    snap = Path(a.cache).parent / "chain_snapshots"; snap.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    chain.to_parquet(snap / f"{a.symbol}_{stamp}.parquet", index=False)
    print(f"       {len(chain)} rows, spot {spot}, NSE time {ts}; saved to {snap}")
    print("[2/3] ANALYSE")
    asof = datetime.strptime(ts, "%d-%b-%Y %H:%M:%S") if ts else datetime.now()
    summ = A.snapshot_summary(chain, spot, asof)
    print(summ.to_string(index=False))
    print("[3/3] REPORT")
    path = report.live_report(Path("outputs") / f"live_{a.symbol}_{stamp}", chain, summ, a.symbol, spot, ts)
    print(f"\nDone. Read {path}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("history", help="download daily bhavcopies and run the full study")
    h.add_argument("--start", required=True); h.add_argument("--end", required=True)
    h.add_argument("--symbol", default="NIFTY", choices=["NIFTY", "BANKNIFTY"])
    h.add_argument("--sources", default="nse_udiff,nse_legacy,mirror",
                   help="comma list, tried in order: nse_udiff, nse_legacy, mirror")
    h.add_argument("--days-before", type=int, default=5, help="straddle entry, trading days before expiry")
    h.add_argument("--name", default=None)
    l = sub.add_parser("live", help="fetch today's option chain and summarise it")
    l.add_argument("--symbol", default="NIFTY")
    for s in (h, l):
        s.add_argument("--cache", default="data/raw"); s.add_argument("--pause", type=float, default=1.0)
    a = p.parse_args()
    history(a) if a.cmd == "history" else live(a)
