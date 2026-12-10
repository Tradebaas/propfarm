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
