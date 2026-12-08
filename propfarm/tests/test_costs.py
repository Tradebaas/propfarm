from datetime import date

import numpy as np

from propfarm.engine import Account, fees
from propfarm.families import INF
from propfarm.lab import simulate

D = date(2026, 12, 8)


def test_fee_mix_uses_minis_where_possible():
    assert fees("MES", "topstep", 25) == 2 * 3.78 + 5 * 1.22
    assert fees("ZN", "topstep", 3) == 3 * 2.62
    assert fees("SIL", "apex", 7) == 3.54 + 2 * 2.72


def test_live_trade_pays_slippage_and_fees():
    a = Account.new("X", "topstep", "noise_area:MES", D, {"eval": 600.0, "funded": 400.0})
    a._open({"dir": 1, "price": 5000.0, "stop": 4990.0})
    n = a.pos["n"]
    assert n == int(600 // ((10 + 0.5) * 5 + 1.22))
    t = a._close(5010.0, "close", D)
    assert t["gross"] == 10 * 5 * n and t["slippage"] == 2 * 0.25 * 5 * n and t["commission"] == round(fees("MES", "topstep", n), 2)
    assert abs(a.B - (t["gross"] - t["slippage"] - t["commission"])) < 0.01 and abs(a.trade_costs - t["slippage"] - t["commission"]) < 0.01


def test_simulate_stop_and_target():
    bars = np.array([[100, 101, 99, 100, 10], [100, 100.5, 97, 98, 10], [98, 99, 97, 98, 10], [98, 99, 97, 98, 10]], float)
    long = np.array([True, False, False, False])
    none = np.zeros(4, bool)
    res = [(long, none, none, none, np.full(4, 2.0), INF, 1), (none, long, none, none, np.full(4, 2.0), 1.0, 1)]
    trades = sorted(simulate(bars, res, 0.25))
    assert trades[0][:6] == (0, 0, 1, 1, 100.0, 98.0) and trades[0][7] == 2.0
    assert trades[1][:6] == (1, 0, 1, -1, 100.0, 98.0) and trades[1][8] == 3.0
