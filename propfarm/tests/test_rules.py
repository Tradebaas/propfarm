from datetime import date

from propfarm.engine import Account

D = date(2026, 12, 8)


def settle_with(a, pnl, day=D):
    a.B += pnl
    a.day_pnl += pnl
    return a.settle(day)


def acct(firm, phase="eval"):
    a = Account.new("X", firm, "close_momentum:MES", D, {"eval": 600.0, "funded": 400.0})
    if phase == "funded":
        a.activate(D)
    return a


def test_topstep_trailing_floor_locks_at_start():
    a = acct("topstep")
    settle_with(a, 1500)
    assert a.floor() == -500
    settle_with(a, 1000)
    assert a.floor() == 0


def test_topstep_consistency_blocks_pass():
    a = acct("topstep")
    settle_with(a, 2900)
    assert settle_with(a, 200) == [] and a.status == "active"
    for _ in range(14):
        settle_with(a, 200)
    assert a.B == 5900 and a.status == "pending"


def test_topstep_payout_sets_floor_to_zero():
    a = acct("topstep", "funded")
    evs = []
    for _ in range(5):
        evs += settle_with(a, 200)
    assert evs == [{"type": "payout", "gross": 500.0, "net": 450.0}]
    assert a.B == 500 and a.floor() == 0


def test_topstep_scaling_limits():
    a = acct("topstep", "funded")
    assert a.max_contracts() == 20
    a.day_start = 1600
    assert a.max_contracts() == 30
    a.day_start = 2500
    assert a.max_contracts() == 50


def test_apex_payout_rules():
    a = acct("apex", "funded")
    for _ in range(4):
        settle_with(a, 600)
    assert a.payouts == []
    evs = settle_with(a, 300)
    assert evs and evs[0]["gross"] == 600.0 and a.B == 2100


def test_apex_consistency_blocks_payout():
    a = acct("apex", "funded")
    settle_with(a, 2000)
    for _ in range(4):
        assert settle_with(a, 260) == []
    assert a.B == 3040


def test_apex_floor_locks_at_100():
    a = acct("apex")
    settle_with(a, 2500)
    assert a.floor() == 100


def test_mll_breach_intrabar_and_dll():
    a = acct("apex")
    a.pos = {"dir": 1, "n": 10, "entry": 5000.0, "stop": 4900.0}
    out = a.on_bar({"o": 5000, "h": 5001, "l": 4975, "c": 4980}, [], D)
    assert out[0]["type"] == "dll" and a.pos is None and a.B == -1000 and a.dll_hit
    b = acct("topstep")
    b.pos = {"dir": 1, "n": 10, "entry": 5000.0, "stop": 4900.0}
    out = b.on_bar({"o": 5000, "h": 5001, "l": 4955, "c": 4980}, [], D)
    assert out[0]["type"] == "breach" and b.status == "failed" and b.B == -2000


def test_apex_ladder_graduates_after_six():
    a = acct("apex", "funded")
    n = 0
    while a.status == "active" and n < 200:
        settle_with(a, 700)
        n += 1
    assert a.status == "graduated" and [p[1] for p in a.payouts] == [1400, 1500, 2000, 2500, 2500, 3000]
