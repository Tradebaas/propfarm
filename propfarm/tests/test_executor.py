from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from propfarm import executor, lab
from propfarm.executor import ET, Executor, combine, entry_blocked, frame, window
from propfarm.topstepx import roundtrips

STRAT = {"id": "orb:MGC", "family": "orb", "market": "MGC", "params": {"minutes": 30, "mode": "breakout", "target_r": 2, "half_stop": 0}}
CONTRACT = {"id": "CON.F.US.MGC.G27", "name": "MGCG7", "tickSize": 0.1, "tickValue": 1.0}


def bars(days=25, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-11-02 00:00", periods=days * 288, freq="5min", tz="UTC")
    idx = idx[idx.tz_convert(ET).weekday < 5]
    c = 4200 * np.exp(np.cumsum(rng.normal(0, 0.0015, len(idx))))
    o = np.r_[4200, c[:-1]]
    h = np.maximum(o, c) + rng.random(len(idx))
    l = np.minimum(o, c) - rng.random(len(idx))
    return pd.DataFrame({"o": o, "h": h, "l": l, "c": c, "v": rng.integers(50, 500, len(idx))}, index=idx)


class Fake:
    def __init__(self, df):
        self.df, self.pos, self.placed = df, None, []

    def contract(self, symbol):
        return CONTRACT

    def bars(self, cid, start, end):
        x = self.df[(self.df.index >= start) & (self.df.index < end)]
        return [{"t": ts.isoformat(), "o": r.o, "h": r.h, "l": r.l, "c": r.c, "v": r.v} for ts, r in x.iterrows()]

    def positions(self, account):
        return [self.pos] if self.pos else []

    def open_orders(self, account):
        return [{"contractId": CONTRACT["id"], "status": 1}] if self.pos else []

    def place(self, account, cid, side, size, sl, tp=None):
        self.placed.append((side, size, sl, tp))
        self.pos = {"contractId": cid, "type": 1 if side == 0 else 2, "size": size, "averagePrice": 0}
        return len(self.placed)

    def close(self, account, cid):
        self.pos = None

    def trades(self, account, start):
        return []


def test_frame_pads_unclosed_slots():
    df = bars()
    day = df.index[-1].tz_convert(ET).date()
    start, _ = window("MGC", day)
    now = start + timedelta(minutes=37)
    a, last = frame(Fake(df).bars("x", start, now), "MGC", day, now)
    assert last == 6 and len(a) == 62 and (a[7:, 4] == 0).all() and (a[7:, 3] == a[6, 3]).all()


def test_entry_matches_lab(tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(executor, "STOP", tmp_path / "STOP")
    df = bars()
    fake = Fake(df)
    ex = Executor.__new__(Executor)
    ex.client, ex.accounts, ex.contracts, ex.state, ex.hist, ex.errors = fake, {STRAT["id"]: 1}, {"MGC": CONTRACT}, {}, {}, {}
    days = sorted({ts.tz_convert(ET).date() for ts in df.index})
    checked = 0
    for day in days[-8:]:
        start, end = window("MGC", day)
        fake.pos = None
        t = start + timedelta(seconds=15)
        while t <= end + timedelta(minutes=5):
            ex.opened_this_tick = False  # run() resets this each cycle; mirror that here
            ex.step(STRAT, t.astimezone(timezone.utc))
            t += timedelta(minutes=5)
        sess = lab.sessions(df, "MGC")
        hist = [sess[d] for d in sorted(sess) if d < day]
        r = executor.evaluate(STRAT, sess[day], hist, day, CONTRACT["tickSize"])
        sims = lab.simulate(sess[day], [r], CONTRACT["tickSize"]) if r is not None else []
        orders = ex.state[day.isoformat()][STRAT["id"]]["orders"]
        assert [o["slot"] for o in orders] == [x[1] for x in sims][:len(orders)]
        assert [o["dir"] for o in orders] == [x[3] for x in sims][:len(orders)]
        checked += len(orders)
    assert checked > 0


def test_roundtrips_fifo_with_fees():
    fills = [
        {"contractId": "C", "creationTimestamp": "2026-12-18T15:00:00Z", "price": 100.0, "size": 2, "side": 0, "fees": 1.0, "profitAndLoss": None},
        {"contractId": "C", "creationTimestamp": "2026-12-18T15:30:00Z", "price": 101.0, "size": 2, "side": 1, "fees": 1.0, "profitAndLoss": 20.0},
    ]
    rt = roundtrips(fills)
    assert rt == [{"contract": "C", "opened": "2026-12-18T15:00:00Z", "closed": "2026-12-18T15:30:00Z", "dir": 1, "size": 2,
                   "entry": 100.0, "exit": 101.0, "gross": 20.0, "fees": 2.0}]


def test_global_flat_gate():
    # Two markets on one account; a position (or working order) anywhere blocks a new entry everywhere.
    conA, conB = {"id": "CON.A"}, {"id": "CON.B"}

    class F:
        pos, orders = [], []

        def positions(self, account):
            return self.pos

        def open_orders(self, account):
            return self.orders

    ex = Executor.__new__(Executor)
    ex.client, ex.contracts = F(), {"MES": conA, "MGC": conB}
    assert ex.account_flat(1) is True                                   # flat
    ex.client.pos = [{"contractId": "CON.B", "size": 1, "type": 1}]
    assert ex.account_flat(1) is False                                  # position on the other market blocks
    ex.client.pos = []
    ex.client.orders = [{"contractId": "CON.A", "status": 1}]
    assert ex.account_flat(1) is False                                  # a working order blocks
    ex.client.orders = []
    ex.opened_this_tick = True
    assert ex.account_flat(1) is False                                  # already entered this cycle blocks


def test_entry_blocked_daily_caps():
    rules = {"dll": 2000.0, "day_target": 3000.0}
    assert entry_blocked(0, rules, 400) is False
    assert entry_blocked(2999, rules, 400) is False
    assert entry_blocked(3000, rules, 400) is True       # daily profit stop (+3k): done for the day
    assert entry_blocked(-1599, rules, 400) is False
    assert entry_blocked(-1600, rules, 400) is True       # daily loss stop: -(2000 - 400)
    assert entry_blocked(5000, {"dll": 2000.0}, 400) is False  # no day_target -> profit never blocks (e.g. funded)


def test_combine_rules():
    assert combine([("d1", 1800.0), ("d2", 1300.0)])["status"] == "active"
    assert combine([("d1", 1400.0), ("d2", 1500.0), ("d3", 300.0)])["status"] == "passed"
    assert combine([("d1", 500.0), ("d2", -2600.0)])["status"] == "failed"
