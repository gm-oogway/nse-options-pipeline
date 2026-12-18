"""
STEP 1: FETCH. Download raw data from NSE and cache it on disk.

Two kinds of data:
  * F&O bhavcopy: NSE's official end-of-day file. One row per contract per day
    (every future and every option strike), with prices, volume and open interest.
    Good for HISTORY: years of daily data.
  * Live option chain: what NSE's option-chain web page shows right now.
    Good for a SNAPSHOT of today. Saving one every day builds up an intraday history.

Sources tried, in order, for each bhavcopy day:
  1. nse_udiff  : NSE's current file format (BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip)
  2. nse_legacy : NSE's old format (foDDMONYYYYbhav.csv.zip), for older dates
  3. mirror     : a public GitHub copy of NSE's old files (NIFTY/BANKNIFTY, 2022-2023 only).
                  Used only when NSE cannot be reached, e.g. from a cloud machine outside India.

NSE sits behind Akamai bot protection, which blocks clients by their TLS fingerprint.
`pip install curl_cffi` lets Python look like a real Chrome browser; without it the code falls
back to plain `requests`, which works for the archive files on most home networks.
"""
from __future__ import annotations

import io
import json
import time
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

try:                                    # browser-like TLS: much less likely to be blocked
    from curl_cffi import requests as _http
    _KW = {"impersonate": "chrome124"}
except ImportError:                     # plain requests: fine for archives on most networks
    import requests as _http
    _KW = {}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}
UDIFF_URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip"
LEGACY_URL = "https://nsearchives.nseindia.com/content/historical/DERIVATIVES/{y}/{mon}/fo{dd}{mon}{y}bhav.csv.zip"
MIRROR_URL = ("https://raw.githubusercontent.com/developerjava80-afk/strategy-squad/main/"
              "data/bhavcopy/historical/derivatives/fo{dd}{mon}{y}bhav.csv")

# Standard columns (NSE's old bhavcopy names; every source is converted to these)
COLS = ["INSTRUMENT", "SYMBOL", "EXPIRY_DT", "STRIKE_PR", "OPTION_TYP", "OPEN", "HIGH", "LOW",
        "CLOSE", "SETTLE_PR", "CONTRACTS", "OPEN_INT", "CHG_IN_OI", "TIMESTAMP"]
UDIFF_MAP = {"TckrSymb": "SYMBOL", "XpryDt": "EXPIRY_DT", "StrkPric": "STRIKE_PR", "OptnTp": "OPTION_TYP",
             "OpnPric": "OPEN", "HghPric": "HIGH", "LwPric": "LOW", "ClsPric": "CLOSE",
             "SttlmPric": "SETTLE_PR", "OpnIntrst": "OPEN_INT", "ChngInOpnIntrst": "CHG_IN_OI",
             "TradDt": "TIMESTAMP"}
INSTR_MAP = {"IDF": "FUTIDX", "IDO": "OPTIDX", "STF": "FUTSTK", "STO": "OPTSTK"}


class Fetcher:
    def __init__(self, cache_dir="data/raw", pause=1.0, verbose=True):
        self.cache = Path(cache_dir); self.cache.mkdir(parents=True, exist_ok=True)
        self.pause, self.verbose = pause, verbose
        self.s = _http.Session(**_KW) if _KW else _http.Session()
        self._warmed = False

    def log(self, *a):
        if self.verbose:
            print(*a, flush=True)

    def _warm(self):
        # Visiting the home page first gives us the cookies NSE expects on later requests.
        if not self._warmed:
            try:
                self.s.get("https://www.nseindia.com/", headers=HEADERS, timeout=20)
            except Exception:
                pass
            self._warmed = True

    def _get(self, url, timeout=30):
        try:
            r = self.s.get(url, headers=HEADERS, timeout=timeout)
            return r.content if r.status_code == 200 else None
        except Exception as e:
            self.log("   request failed:", type(e).__name__, str(e)[:80])
            return None

    # ---------------- bhavcopy ----------------
    def bhavcopy_day(self, d: date, sources=("nse_udiff", "nse_legacy", "mirror")):
        """Return (DataFrame in standard columns, source name) for one day, or (None, None)."""
        cached = self.cache / f"fo_{d:%Y%m%d}.parquet"
        if cached.exists():
            df = pd.read_parquet(cached)
            return df, df.attrs.get("source", "cache")
        for src in sources:
            df = None
            if src.startswith("nse"):
                self._warm()
            if src == "nse_udiff":
                body = self._get(UDIFF_URL.format(ymd=f"{d:%Y%m%d}"))
                if body and body[:2] == b"PK":
                    df = _parse_udiff(_unzip(body))
            elif src == "nse_legacy" and d < date(2024, 7, 8):
                mon = d.strftime("%b").upper()
                body = self._get(LEGACY_URL.format(y=d.year, mon=mon, dd=f"{d:%d}"))
                if body and body[:2] == b"PK":
                    df = _parse_legacy(_unzip(body))
            elif src == "mirror" and date(2022, 1, 1) <= d <= date(2023, 12, 31):
                mon = d.strftime("%b").upper()
                body = self._get(MIRROR_URL.format(y=d.year, mon=mon, dd=f"{d:%d}"))
                if body and body[:12].startswith(b"INSTRUMENT"):
                    df = _parse_legacy(body)
            if df is not None and len(df):
                df.attrs["source"] = src
                df.to_parquet(cached, index=False)
                return df, src
        return None, None

    def bhavcopy_range(self, start: date, end: date, symbols=("NIFTY", "BANKNIFTY"),
                       sources=("nse_udiff", "nse_legacy", "mirror")):
        frames, used = [], {}
        d = start
        while d <= end:
            if d.weekday() < 5:
                was_cached = (self.cache / f"fo_{d:%Y%m%d}.parquet").exists()
                df, src = self.bhavcopy_day(d, sources)
                if df is None:
                    self.log(f"{d}  no file (holiday, or every source failed)")
                else:
                    df = df[df.SYMBOL.isin(symbols) & df.INSTRUMENT.isin(["FUTIDX", "OPTIDX"])]
                    frames.append(df); used[src] = used.get(src, 0) + 1
                    self.log(f"{d}  {len(df):6d} rows  from {src}")
                if not was_cached:
                    time.sleep(self.pause)          # be polite to NSE's servers
            d += timedelta(days=1)
        if not frames:
            raise RuntimeError("No bhavcopy downloaded. See README > Troubleshooting.")
        out = pd.concat(frames, ignore_index=True).sort_values(["TIMESTAMP", "SYMBOL", "EXPIRY_DT", "STRIKE_PR"])
        out.attrs["sources"] = used
        return out.reset_index(drop=True)

    # ---------------- live option chain ----------------
    def option_chain(self, symbol="NIFTY"):
        """Live option chain from nseindia.com as a tidy DataFrame (one row per strike x CE/PE).
        NSE changes this API from time to time, so two known endpoints are tried."""
        self._warm()
        try:
            self.s.get("https://www.nseindia.com/option-chain", headers=HEADERS, timeout=20)
        except Exception:
            pass
        api = dict(HEADERS, Accept="application/json, text/plain, */*",
                   Referer="https://www.nseindia.com/option-chain")
        rows, spot, ts = [], None, None
        # (a) contract-info -> list of expiries; option-chain-v3 per expiry
        try:
            info = self.s.get(f"https://www.nseindia.com/api/option-chain-contract-info?symbol={symbol}",
                              headers=api, timeout=20).json()
            for exp in info.get("expiryDates", [])[:6]:
                j = self.s.get("https://www.nseindia.com/api/option-chain-v3?type=Indices"
                               f"&symbol={symbol}&expiry={exp}", headers=api, timeout=20).json()
                rec = j.get("records", {})
                spot, ts = rec.get("underlyingValue", spot), rec.get("timestamp", ts)
                rows += _chain_rows(rec.get("data", []), exp)
                time.sleep(self.pause)
        except Exception as e:
            self.log("option-chain-v3 failed:", type(e).__name__, str(e)[:80])
        # (b) older single endpoint
        if not rows:
            try:
                j = self.s.get(f"https://www.nseindia.com/api/option-chain-indices?symbol={symbol}",
                               headers=api, timeout=20).json()
                rec = j.get("records", {})
                spot, ts = rec.get("underlyingValue"), rec.get("timestamp")
                rows = _chain_rows(rec.get("data", []), None)
            except Exception as e:
                self.log("option-chain-indices failed:", type(e).__name__, str(e)[:80])
        if not rows:
            raise RuntimeError("Could not read NSE's option chain. NSE may have changed the API, or is "
                               "blocking this network. Try again with curl_cffi installed, from an Indian IP.")
        df = pd.DataFrame(rows)
        df["EXPIRY_DT"] = pd.to_datetime(df.EXPIRY_DT, format="mixed", dayfirst=True)
        df.attrs.update(spot=spot, timestamp=ts, symbol=symbol)
        return df


def _unzip(body: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        return z.read(z.namelist()[0])


def _parse_legacy(csv_bytes: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(csv_bytes))
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]
    df.columns = [c.strip() for c in df.columns]
    df["TIMESTAMP"] = pd.to_datetime(df.TIMESTAMP, format="%d-%b-%Y")
    df["EXPIRY_DT"] = pd.to_datetime(df.EXPIRY_DT, format="%d-%b-%Y")
    for c in ["INSTRUMENT", "SYMBOL", "OPTION_TYP"]:
        df[c] = df[c].astype(str).str.strip()
    return df[COLS]


def _parse_udiff(csv_bytes: bytes) -> pd.DataFrame:
    raw = pd.read_csv(io.BytesIO(csv_bytes))
    raw.columns = [c.strip().lstrip("\ufeff") for c in raw.columns]
    df = raw.rename(columns=UDIFF_MAP)
    df["INSTRUMENT"] = raw["FinInstrmTp"].astype(str).str.strip().map(INSTR_MAP)
    df["SYMBOL"] = df.SYMBOL.astype(str).str.strip()
    df["OPTION_TYP"] = df.OPTION_TYP.fillna("XX").astype(str).str.strip()
    df["STRIKE_PR"] = df.STRIKE_PR.fillna(0.0)
    lot = raw["NewBrdLotQty"].replace(0, pd.NA)
    df["CONTRACTS"] = raw["TtlTradgVol"] / lot      # UDiFF volume is in units; old files counted contracts
    df["TIMESTAMP"] = pd.to_datetime(df.TIMESTAMP)
    df["EXPIRY_DT"] = pd.to_datetime(df.EXPIRY_DT)
    df["UNDERLYING"] = raw.get("UndrlygPric")       # spot index close: only in the new format
    return df.dropna(subset=["INSTRUMENT"])[COLS + ["UNDERLYING"]]


def _chain_rows(data, exp):
    out = []
    for item in data:
        e = exp or item.get("expiryDate") or item.get("expiryDates")
        for side in ("CE", "PE"):
            leg = item.get(side)
            if not leg:
                continue
            out.append({"EXPIRY_DT": e, "STRIKE_PR": item.get("strikePrice"), "OPTION_TYP": side,
                        "LTP": leg.get("lastPrice"), "BID": leg.get("buyPrice1"), "ASK": leg.get("sellPrice1"),
                        "IV_NSE": leg.get("impliedVolatility"), "OPEN_INT": leg.get("openInterest"),
                        "CHG_IN_OI": leg.get("changeinOpenInterest"),
                        "VOLUME": leg.get("totalTradedVolume")})
    return out
