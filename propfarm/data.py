import time

import pandas as pd
import requests

from .config import MARKETS, STORE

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
    global _session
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
                _session = None  # drop the session so the next attempt re-primes the cookie
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed for {symbol}: {last}")


def load(market):
    path = STORE / "bars" / market
    if not any(path.glob("*.parquet")):
        return EMPTY
    return pd.read_parquet(path).sort_index()


def save(market, df, days=None):
    path = STORE / "bars" / market
    path.mkdir(parents=True, exist_ok=True)
    for day, part in df.groupby(df.index.date):
        if days is None or day in days:
            part.to_parquet(path / f"{day}.parquet")


def load_vix():
    path = STORE / "vix.parquet"
    return pd.read_parquet(path)["close"] if path.exists() else pd.Series(dtype=float, name="close", index=pd.Index([], dtype=str))


def update(now):
    bars, errors = {}, {}
    for market, spec in MARKETS.items():
        old = load(market)
        gap = (now - old.index[-1]).days if len(old) else None
        try:
            new = fetch(spec["yahoo"], "60d" if gap is None or gap > 4 else "5d")
            new = new[(new.index.second == 0) & (new.index.minute % 5 == 0) & (new.index + pd.Timedelta(minutes=5) <= now)]
            df = pd.concat([old, new])
            df = df[~df.index.duplicated(keep="last")].sort_index()
            save(market, df, set(new.index.date))
        except Exception as e:
            errors[market] = str(e)
            df = old
        bars[market] = df
    try:
        new = fetch("^VIX", "6mo", "1d")["c"]
        new.index = new.index.tz_convert("America/New_York").strftime("%Y-%m-%d")
        vix = pd.concat([load_vix(), new.rename("close")])
        vix = vix[~vix.index.duplicated(keep="last")].sort_index()
        vix.to_frame().to_parquet(STORE / "vix.parquet")
    except Exception as e:
        errors["VIX"] = str(e)
    return bars, errors
