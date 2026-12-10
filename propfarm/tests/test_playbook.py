import pandas as pd

from propfarm import playbook
from propfarm.config import PLAYBOOKS

CAT = [{"sid": 0, "family": "orb", "market": "MES", "retired": None}, {"sid": 1, "family": "gap", "market": "MES", "retired": None}]


def trades(rows):
    return pd.DataFrame(rows, columns=["sid", "day", "t_in", "dist", "r", "cost_r", "mae_r"])


def state(after, picks):
    return {"playbooks": {name: [{"week": "2026-W50", "after": after, "picks": picks}] for name in PLAYBOOKS}}


def test_buys_up_to_caps_only_after_picks_were_made():
    st = state("2026-12-08", [[0, "topstep", "mid"], [1, "apex", "mid"]])
    out = playbook.run(trades([]), CAT, st, ["2026-12-08", "2026-12-09"])[0]
    caps = PLAYBOOKS["top3"]["caps"]
    assert out["total"]["days"] == 1 and out["total"]["start"] == "2026-12-09"
    assert out["total"]["bought"] == caps["topstep"] + caps["apex"]
    assert out["total"]["fees"] == caps["topstep"] * 49 + caps["apex"] * 109
    assert {a["sid"] for a in out["accounts"] if a["firm"] == "topstep"} == {0}


def test_failed_account_is_replaced_next_day_and_pass_is_counted():
    st = state("2026-12-07", [[0, "topstep", "mid"]])
    # day 1: a 4R loss at $1,000 risk breaches the $2,000 max loss; day 2: replacements buy in; days 3-4: two winners
    # pass the evaluation within Topstep's 55% consistency rule
    rows = [(0, "2026-12-08", 10, 10.0, -4.0, 0.0, 4.0), (0, "2026-12-10", 10, 10.0, 1.8, 0.0, 0.1), (0, "2026-12-11", 10, 10.0, 1.8, 0.0, 0.1)]
    out = playbook.run(trades(rows), CAT, st, ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"])[0]
    t = out["total"]
    assert t["failed"] == 5 and t["bought"] == 10
    assert t["passed"] == 5


def _days(n):
    return [f"2026-12-{d:02d}" for d in range(8, 8 + n)]


def test_stop_after_first_payout_and_compare():
    st = state("2026-12-07", [[0, "topstep", "mid"]])
    days = _days(10)
    rows = [(0, days[0], 10, 10.0, 1.8, 0.0, 0.1), (0, days[1], 10, 10.0, 1.8, 0.0, 0.1)]
    rows += [(0, d, 10, 10.0, 0.5, 0.0, 0.1) for d in days[3:9]]
    out = {b["name"]: b for b in playbook.run(trades(rows), CAT, st, days)}
    stop, base = out["top10_stop1"], out["top10"]
    assert base["total"]["payouts"] == 5 and stop["total"]["payouts"] == 5
    assert any(a["reason"] == "stopped after payout" for a in stop["accounts"])
    assert stop["total"]["bought"] > base["total"]["bought"]
    rows_cmp = {c["name"]: c for c in playbook.compare(list(out.values()))}
    assert rows_cmp["top10_stop1"]["base"] == "top10" and rows_cmp["top10_stop1"]["net"]["verdict"] == "te vroeg"


def test_topstep_only_waits_for_free_funded_spot():
    st = state("2026-12-07", [[0, "topstep", "mid"]])
    days = _days(4)
    rows = [(0, days[0], 10, 10.0, 1.8, 0.0, 0.1), (0, days[1], 10, 10.0, 1.8, 0.0, 0.1)]
    out = {b["name"]: b for b in playbook.run(trades(rows), CAT, st, days)}["top10_topstep"]
    funded = [a for a in out["accounts"] if a["phase"] == "funded"]
    pending = [a for a in out["accounts"] if a["status"] == "pending"]
    assert len(funded) == 5 and len(pending) == 10


def test_verdict_needs_band_outside_zero():
    assert playbook.verdict(None, None) == "te vroeg"
    assert playbook.verdict(0.1, 0.3) == "beter" and playbook.verdict(-0.3, -0.1) == "slechter" and playbook.verdict(-0.1, 0.2) == "nog niet te zeggen"
