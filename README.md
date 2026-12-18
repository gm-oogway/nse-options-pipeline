# nse-options-pipeline

A small pipeline that pulls NIFTY options data from NSE, cleans it, runs a few tests and writes a report with charts.

```
python run.py history --start 2024-07-08 --end 2026-12-17   # daily data, full study
python run.py live --symbol NIFTY                            # current option chain snapshot
```

Each run writes to `outputs/<run name>/`. Start with `findings.md`.

## Setup

```
git clone https://github.com/gm-oogway/nse-options-pipeline
cd nse-options-pipeline
python -m venv .venv
.venv\Scripts\activate        (Windows)
source .venv/bin/activate     (Mac/Linux)
pip install -r requirements.txt
```

## What each step does

1. **Fetch** (`pipeline/fetch.py`). Downloads the NSE F&O bhavcopy for each trading day. This is NSE's end of day file, with one row per contract (every future and option strike) and its prices, volume and open interest. Files are cached in `data/raw/`, so a day is only downloaded once. The `live` command reads NSE's option chain API instead and saves a snapshot to `data/chain_snapshots/`.
2. **Clean** (`pipeline/analytics.py`). Keeps NIFTY contracts that actually traded, because untraded strikes have stale prices. Gets the forward price for each expiry from put-call parity, then converts option prices to implied volatility with Black-76 (out of the money options only). Builds daily index returns from futures, using the same contract on both days so rollovers don't create fake jumps.
3. **Analyse** (`pipeline/analytics.py`). Four tests:
   - 30 day implied vol (interpolated like India VIX) against the volatility that actually followed. The gap is the variance risk premium.
   - Selling the ATM straddle 5 trading days before every expiry, once unhedged and once delta hedged daily, with a t-stat to check whether the average is more than luck.
   - Put-call ratio (OI) against the next 5 day return.
   - Max pain against the market's own forward, as a forecast of the expiry settlement.
4. **Report** (`pipeline/report.py`). Charts as PNG, `findings.md`, `results.json` and a trade by trade CSV.

## Data sources

For each day the fetcher tries these in order:

- `nse_udiff`: NSE's current file format, `BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip`
- `nse_legacy`: NSE's old format, for dates before 8 July 2024
- `mirror`: a public GitHub copy of NSE's old files (NIFTY and BANKNIFTY, 2022 and 2023 only), useful if NSE blocks your network

The findings file lists which source each day came from.

## Results

| | 2022 to 2023 (493 days, 102 expiries) | Jul 2024 to Dec 2026 (605 days, 127 expiries) |
|---|---|---|
| 30 day implied vol, average | 14.8% | 13.1% |
| Vol over the next month, average | 13.0% | 12.5% |
| Days when implied was above what followed | 73% | 65% (51% in 2026) |
| Short ATM straddle, unhedged, avg P&L per trade (t-stat) | -29.9 pts (-1.4) | -26.5 pts (-1.1) |
| Same trade, delta hedged daily | +14.2 pts (+1.5) | +14.9 pts (+1.0) |
| PCR vs next 5 day return, correlation | 0.03 | 0.09 (noise band 0.18) |
| Expiry forecast error 5 days ahead, max pain vs forward | 1.77% vs 1.75% | 1.67% vs 1.59% |

Full reports: [`outputs/nifty_2024_2026/findings.md`](outputs/nifty_2024_2026/findings.md) (downloaded from NSE) and [`outputs/nifty_2022_2023/findings.md`](outputs/nifty_2022_2023/findings.md) (old format files from the mirror).

Summary: options were usually priced above the volatility that followed, but the gap has been getting smaller and reversed in 2026. Selling straddles was not reliably profitable once direction risk is included, and neither PCR nor max pain predicted anything. P&L is per unit of the index and before costs (brokerage, STT, slippage).

`notebooks/nse_options_analysis.ipynb` goes through the same ideas step by step (smile, Greeks, term structure, implied vs realised vol, PCR, max pain). It reads `data/nse_fo_index_options_2022_2023.parquet`, which is not in the repo because of its size (25 MB). Running `python run.py history --start 2022-01-01 --end 2023-12-31` caches the same days in `data/raw/`, one file per day, and those can be concatenated into it.

## If something fails

- NSE downloads give 403 or time out: make sure `curl_cffi` is installed (`pip install curl_cffi`). NSE's bot filter blocks clients that don't look like a browser, and it also blocks many cloud and non-Indian IPs, so run it from a normal connection in India.
- `live` fails: NSE changes the option chain API now and then. The bhavcopy history uses plain archive files and is more stable.
