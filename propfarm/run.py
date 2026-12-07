import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import data, summary
from .config import MARKETS
from .engine import Portfolio

OUT = Path(__file__).parent / "out"


def _save(path, state, trades, summ):
    path.mkdir(parents=True, exist_ok=True)
    (path / "state.json").write_text(json.dumps(state, separators=(",", ":")))
    (path / "summary.json").write_text(json.dumps(summ, separators=(",", ":")))
    with open(path / "trades.jsonl", "a") as f:
        for t in trades:
            f.write(json.dumps(t, separators=(",", ":")) + "\n")


def live():
    now = pd.Timestamp(datetime.now(timezone.utc)).floor("min")
    bars, errors = data.update(now)
    path = OUT / "live"
    sf = path / "state.json"
    state = json.loads(sf.read_text()) if sf.exists() else {}
    p = Portfolio(state)
    if not p.live_start:
        p.live_start = now.isoformat()
    p.run(bars, pd.Timestamp(p.live_start), now)
    _save(path, p.state(), p.new_trades, summary.build(p, bars, errors, now.isoformat(), "live"))
    print(f"live ok: cash={p.cash:.2f} accounts={len(p.accounts)} errors={errors}")


def replay(warmup_days=22):
    bars = {m: data.load(m) for m in MARKETS}
    first = min(df.index[0] for df in bars.values() if len(df))
    last = max(df.index[-1] for df in bars.values() if len(df))
    start = first + timedelta(days=warmup_days)
    path = OUT / "replay"
    if (path / "trades.jsonl").exists():
        (path / "trades.jsonl").unlink()
    p = Portfolio()
    p.live_start = start.isoformat()
    p.run(bars, start, last + timedelta(hours=1))
    _save(path, p.state(), p.new_trades, summary.build(p, bars, {}, last.isoformat(), "replay"))
    print(f"replay ok: {start.date()}..{last.date()} cash={p.cash:.2f} accounts={len(p.accounts)}")


if __name__ == "__main__":
    {"live": live, "replay": replay}[sys.argv[1]]()
