import time
from pathlib import Path

import pandas as pd
import requests

from .config import MARKETS

BARS_DIR = Path(__file__).parent / "data" / "bars"
HOSTS = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15"}


def fetch(symbol, rng):
    last = None
    for host in HOSTS:
        for attempt in range(3):
            try:
                r = requests.get(
                    f"https://{host}/v8/finance/chart/{symbol}",
                    params={"interval": "5m", "range": rng, "includePrePost": "true"},
                    headers=HEADERS, timeout=20,
                )
                r.raise_for_status()
                res = r.json()["chart"]["result"][0]
                q = res["indicators"]["quote"][0]
                df = pd.DataFrame({
                    "ts": pd.to_datetime(res["timestamp"], unit="s", utc=True),
                    "o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"],
                }).dropna(subset=["o", "h", "l", "c"])
                return df.set_index("ts")
            except Exception as e:
                last = e
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed for {symbol}: {last}")


def load(market):
    path = BARS_DIR / f"{market}.csv.gz"
    if not path.exists():
        return pd.DataFrame(columns=["o", "h", "l", "c", "v"], index=pd.DatetimeIndex([], tz="UTC", name="ts"))
    df = pd.read_csv(path, index_col="ts", parse_dates=["ts"])
    df.index = pd.to_datetime(df.index, utc=True)
    return df


def update(now):
    BARS_DIR.mkdir(parents=True, exist_ok=True)
    bars, errors = {}, {}
    for market, spec in MARKETS.items():
        old = load(market)
        try:
            new = fetch(spec["yahoo"], "60d" if len(old) == 0 else "5d")
            df = pd.concat([old, new])
            df = df[~df.index.duplicated(keep="last")].sort_index()
            aligned = (df.index.second == 0) & (df.index.minute % 5 == 0)
            df = df[aligned & (df.index + pd.Timedelta(minutes=5) <= now)]
            df.to_csv(BARS_DIR / f"{market}.csv.gz", index_label="ts")
        except Exception as e:
            errors[market] = str(e)
            df = old
        bars[market] = df
    return bars, errors
