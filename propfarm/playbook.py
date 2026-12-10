"""Playbooks: what a trader running a fixed set of accounts would have earned.

Each week, at the first lab run of that week, every playbook freezes its picks from what the lab knew at that moment
(strategy, firm, risk profile). From the next session on, accounts are bought on those picks up to the cap per firm,
and a closed account is replaced the next trading day with a pick from the current week. An account keeps trading
its own strategy until it fails, expires, graduates or the strategy is retired. Picks are stored, so the past is never
re-picked with hindsight.
"""
from datetime import date, timedelta

import numpy as np

from .config import FIRMS, LAB, PLAYBOOKS
from .engine import Account
from .shadow import DEAD, _housekeep, _trade

LIVE = ("active", "pending")


def pick(board, sl, spec, week, rng_seed):
    active = board[board["retired"].isna() & ~board["knocked_out"]]
    if spec["pick"] == "random":
        rng = np.random.default_rng(rng_seed)
        sids = rng.choice(active["sid"].to_numpy(), size=min(spec["n"], len(active)), replace=False).tolist()
        return [[int(s), firm, spec["profile"]] for s in sids for firm in FIRMS]
    ranked = active[active["rank"].notna()].sort_values("rank")
    picks = []
    for sid in ranked["sid"].head(spec["n"]):
        for firm in FIRMS:
            own = sl[(sl["sid"] == sid) & (sl["firm"] == firm)].sort_values(["ev", "p_pass", "pnl"], ascending=False, na_position="last")
            profile = own["profile"].iloc[0] if len(own) else "mid"
            picks.append([int(sid), firm, str(profile)])
    return picks


def update_picks(state, board, sl, last_day, week):
    book = state.setdefault("playbooks", {})
    for name, spec in PLAYBOOKS.items():
        hist = book.setdefault(name, [])
        if hist and hist[-1]["week"] == week:
            continue
        seed = int(week.replace("-W", "")) * 31 + len(name)
        hist.append({"week": week, "after": last_day, "picks": pick(board, sl, spec, week, seed)})
        del hist[:-60]


def run(trades, cat, state, days):
    """Play every playbook forward over the live trading days. Returns one summary per playbook."""
    by_day = {}
    for sid, day, dist, r, cost_r, mae_r, t_in in zip(*(trades[c].tolist() for c in ("sid", "day", "dist", "r", "cost_r", "mae_r", "t_in"))):
        by_day.setdefault(day, {}).setdefault(sid, []).append((t_in, dist, r, cost_r, mae_r))
    out = []
    for name, spec in PLAYBOOKS.items():
        hist = state.get("playbooks", {}).get(name, [])
        out.append(_play(name, spec, hist, by_day, cat, days))
    return out


def _play(name, spec, hist, by_day, cat, days):
    res = {"name": name, "label": spec["label"], "caps": spec["caps"], "weeks": [], "accounts": [], "picks": []}
    if not hist:
        return res
    start = hist[0]["after"]
    live_days = [d for d in days if d > start]
    open_, closed, seq, weeks = [], [], 0, {}
    for d in live_days:
        dd = date.fromisoformat(d)
        wk = "{}-W{:02d}".format(*tuple(dd.isocalendar())[:2])
        w = weeks.setdefault(wk, {"week": wk, "bought": 0, "passed": 0, "funded": 0, "failed": 0, "payouts": 0, "paid": 0.0, "fees": 0.0})
        picks = next((h["picks"] for h in reversed(hist) if h["after"] < d), None)
        cost0 = sum(a.cost for a in open_)
        for a in open_:
            retired = cat[a.sid]["retired"]
            if retired and d > retired and a.status in LIVE:
                a.status, a.reason, a.closed_on = "stopped", "strategy retired", d
                continue
            was_pending = a.status == "pending"
            _housekeep(a, dd, FIRMS[a.firm])
            if was_pending and a.phase == "funded":
                w["funded"] += 1
        w["fees"] += sum(a.cost for a in open_) - cost0
        for a in [x for x in open_ if x.status in DEAD]:
            w["failed"] += a.status in ("failed", "expired")
            closed.append(a)
        open_ = [x for x in open_ if x.status not in DEAD]
        if picks:
            for firm, cap in spec["caps"].items():
                mine = [p for p in picks if p[1] == firm]
                while mine and sum(a.firm == firm for a in open_) < cap:
                    load = {tuple(p): sum((a.sid, a.firm, a.profile) == tuple(p) for a in open_) for p in mine}
                    sid, _, profile = min(mine, key=lambda p: load[tuple(p)])
                    seq += 1
                    a = Account.new(f"{name}-{seq}", firm, f"{cat[sid]['family']}:{cat[sid]['market']}", dd, dict(LAB["profiles"][profile]))
                    a.sid, a.profile, a.passed_on, a.stake, a.pnl = sid, profile, None, 0.0, 0.0
                    a.cost = FIRMS[firm]["eval_price"]
                    a.next_rebill = (dd + timedelta(days=FIRMS[firm].get("rebill_days", 30))).isoformat()
                    open_.append(a)
                    w["bought"] += 1
                    w["fees"] += a.cost
        todays = by_day.get(d, {})
        for a in open_:
            for x in sorted(todays.get(a.sid, [])):
                _trade(a, *x[1:])
            for ev in a.settle(dd):
                if ev["type"] == "pass":
                    a.passed_on = d
                    w["passed"] += 1
                elif ev["type"] == "payout":
                    w["payouts"] += 1
                    w["paid"] += ev["net"]
            a.history = []
            if a.status in DEAD and not a.closed_on:
                a.closed_on = d
    for w in weeks.values():
        w["net"] = w["paid"] - w["fees"]
    res["weeks"] = list(weeks.values())
    res["total"] = {k: sum(w[k] for w in res["weeks"]) for k in ("bought", "passed", "funded", "failed", "payouts", "paid", "fees", "net")}
    res["total"]["days"] = len(live_days)
    res["total"]["start"] = live_days[0] if live_days else None
    res["accounts"] = [_row(a) for a in open_ + closed[-40:]]
    res["picks"] = [{"sid": s, "firm": f, "profile": p, "family": cat[s]["family"], "market": cat[s]["market"]} for s, f, p in hist[-1]["picks"]]
    res["picked_week"] = hist[-1]["week"]
    return res


def _row(a):
    return {"id": a.id, "sid": a.sid, "firm": a.firm, "profile": a.profile, "family": a.stream.split(":")[0], "market": a.market,
            "opened": a.opened, "status": a.status, "phase": a.phase, "reason": a.reason, "balance": round(a.B, 2),
            "trades": a.trades, "payouts": len(a.payouts), "paid": round(sum(p[2] for p in a.payouts), 2), "fees": a.cost}
