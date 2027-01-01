"""Collect the lab's 5-minute bars, out-of-band from the sim.

Runs on the Mac, reusing the executor's TopStep session (REST only, no hub, so it never disturbs the
naked-zone-bot or the executor). TopStep serves every lab market with history, so this both feeds the
daily sim and backfills any gap. VIX comes from Yahoo, which the Mac's residential IP can still reach.
CI never fetches, which is why a vendor rate-limit can no longer freeze the lab.
"""
from datetime import datetime, timedelta, timezone

import pandas as pd

from . import data
from .config import BARS, MARKETS


def _fetch(client, market, start, end):
    contract = client.contract(market)
    raw = client.bars(contract["id"], start, end)
    if not raw:
        return data.EMPTY
    df = pd.DataFrame(raw)
    df = df.set_index(pd.to_datetime(df["t"], utc=True))[["o", "h", "l", "c", "v"]]
    df.index.name = "ts"
    df = df[df.index.notna()].dropna(subset=["o", "h", "l", "c"])
    return df[~df.index.duplicated(keep="last")].sort_index()


def collect():
    from . import executor
    executor.settings()  # load TOPSTEPX_* from ~/.propfarm/topstepx.env and build the client exactly as the executor does
    now = pd.Timestamp(datetime.now(timezone.utc)).floor("min")
    client = executor.make_client()
    errors = {}
    for market in MARKETS:
        old = data.load(market)
        start = (old.index[-1] - timedelta(days=1)) if len(old) else (now - timedelta(days=50))
        try:
            new = _fetch(client, market, start, now)
            new = new[(new.index.second == 0) & (new.index.minute % 5 == 0) & (new.index + pd.Timedelta(minutes=5) <= now)]
            df = pd.concat([old, new])
            df = df[~df.index.duplicated(keep="last")].sort_index()
            data.save(market, df, set(new.index.date))
        except Exception as e:
            errors[market] = str(e)
    try:
        vx = data.fetch("^VIX", "6mo", "1d")["c"]
        vx.index = vx.index.tz_convert("America/New_York").strftime("%Y-%m-%d")
        vix = pd.concat([data.load_vix(), vx.rename("close")])
        vix = vix[~vix.index.duplicated(keep="last")].sort_index()
        vix.to_frame().to_parquet(BARS / "vix.parquet")
    except Exception as e:
        errors["VIX"] = str(e)
    ok = len(MARKETS) - len([k for k in errors if k != "VIX"])
    print(f"bars ok: {ok}/{len(MARKETS)} markets through {now.date()} errors={errors}")


if __name__ == "__main__":
    collect()
