import time

import pandas as pd
import requests

from .config import BARS, MARKETS

HOSTS = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}
EMPTY = pd.DataFrame(columns=["o", "h", "l", "c", "v"], index=pd.DatetimeIndex([], tz="UTC", name="ts"))

_session = None


def _client():
    """A session primed with Yahoo's consent cookie. Without it the chart API returns 200 with only meta
    and no candles, which surfaced as a KeyError on 'timestamp' and silently froze the lab."""
    global _session
    if _session is None:
        s = requests.Session()
        s.headers.update(HEADERS)
        for url in ("https://fc.yahoo.com", "https://finance.yahoo.com"):
            try:
                s.get(url, timeout=10)
                if len(s.cookies):
                    break
            except Exception:
                pass
        _session = s
    return _session


def fetch(symbol, rng, interval="5m"):
    last = None
    for host in HOSTS:
        for attempt in range(3):
            try:
                r = _client().get(
                    f"https://{host}/v8/finance/chart/{symbol}",
                    params={"interval": interval, "range": rng, "includePrePost": "true"},
                    timeout=20,
                )
                r.raise_for_status()
                res = r.json()["chart"]["result"][0]
                if "timestamp" not in res:
                    raise RuntimeError("no candles (meta-only response)")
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
    path = BARS / "bars" / market
    files = sorted(path.glob("*.parquet"))
    if not files:
        return EMPTY
    # Read each file on its own and concat: a directory read unifies the schema on the first file and
    # silently drops files whose index name differs (the store mixes "ts"- and "t"-named vintages).
    df = pd.concat([pd.read_parquet(f) for f in files])
    df.index.name = "ts"
    df = df[df.index.notna()].sort_index()
    return df[~df.index.duplicated(keep="last")]


def save(market, df, days=None):
    path = BARS / "bars" / market
    path.mkdir(parents=True, exist_ok=True)
    for day, part in df.groupby(df.index.date):
        if days is None or day in days:
            part.to_parquet(path / f"{day}.parquet")


def load_vix():
    path = BARS / "vix.parquet"
    return pd.read_parquet(path)["close"] if path.exists() else pd.Series(dtype=float, name="close", index=pd.Index([], dtype=str))


def update(now):
    """Sim side: bars are collected out-of-band by propfarm.bars (on a box whose IP the data vendors don't
    block) and read here from the bars store. CI never fetches, so a vendor rate-limit can't freeze the lab."""
    return {m: load(m) for m in MARKETS}, {}
