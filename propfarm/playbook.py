"""Playbooks: what a trader running a fixed set of accounts would have earned.

Each week, at the first lab run of that week, every playbook freezes its picks from what the lab knew at that moment
(strategy, firm, risk profile). From the next session on, accounts are bought on those picks up to the cap per firm,
and a closed account is replaced the next trading day with a pick from the current week. An account keeps trading
its own strategy until it fails, expires, graduates or the strategy is retired. Picks are stored, so the past is never
re-picked with hindsight.
"""
import json
import math
from datetime import date, timedelta

import numpy as np

from .config import COMPARE, FIRMS, LAB, PLAYBOOKS
from .engine import Account
from .shadow import _housekeep, _trade

LIVE = ("active", "pending")
DEAD = ("failed", "expired", "graduated", "stopped")


def pick(board, sl, spec, week, rng_seed):
    active = board[board["retired"].isna() & ~board["knocked_out"]]
    if spec["pick"] == "random":
        rng = np.random.default_rng(rng_seed)
        sids = rng.choice(active["sid"].to_numpy(), size=min(spec["n"], len(active)), replace=False).tolist()
    else:
        sids = active[active["rank"].notna()].sort_values("rank")["sid"].head(spec["n"]).tolist()
    picks = []
    for sid in sids:
        for firm in FIRMS:
            profile = spec.get("profile")
            if profile is None:
                own = sl[(sl["sid"] == sid) & (sl["firm"] == firm)].sort_values(["ev", "p_pass", "pnl"], ascending=False, na_position="last")
                profile = own["profile"].iloc[0] if len(own) else "mid"
            picks.append([int(sid), firm, str(profile)])
    return picks


def update_picks(state, board, sl, last_day, week):
    """Freeze this week's picks. A pick that no session has been played on yet may still be redone (for example after
    a change of the playbook's rules); once a session has been played on it, it is fixed."""
    book = state.setdefault("playbooks", {})
    for name, spec in PLAYBOOKS.items():
        hist = book.setdefault(name, [])
        sig = json.dumps(spec, sort_keys=True)
        if hist and hist[-1]["week"] == week:
            if hist[-1]["after"] < last_day or hist[-1].get("spec") == sig:
                continue
            hist.pop()
        seed = int(week.replace("-W", "")) * 31 + len(name)
        hist.append({"week": week, "after": last_day, "spec": sig, "picks": pick(board, sl, spec, week, seed)})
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
    res = {"name": name, "label": spec["label"], "group": spec["group"], "caps": spec["caps"], "weeks": [], "accounts": [], "picks": [],
           "profile": spec.get("profile"), "stop_after_payouts": spec.get("stop_after_payouts")}
    if not hist:
        return res
    start = hist[0]["after"]
    live_days = [d for d in days if d > start]
    open_, closed, seq, weeks = [], [], 0, {}
    # copies of one strategy bought on the same day at the same firm and size trade identically: for the statistics
    # they count as one observation
    uniq_bought, uniq_passed, uniq_done = set(), set(), set()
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
            if was_pending and sum(x.firm == a.firm and x.phase == "funded" and x.status == "active" for x in open_) >= FIRMS[a.firm]["max_funded"]:
                continue  # passed, but the firm's limit of funded accounts is reached: it waits for a free spot
            _housekeep(a, dd, FIRMS[a.firm])
            if was_pending and a.phase == "funded":
                w["funded"] += 1
        w["fees"] += sum(a.cost for a in open_) - cost0
        for a in [x for x in open_ if x.status in DEAD]:
            w["failed"] += a.status in ("failed", "expired")
            uniq_done.add(a.key)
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
                    a.key = (sid, firm, profile, d)
                    uniq_bought.add(a.key)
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
                    uniq_passed.add(a.key)
                elif ev["type"] == "payout":
                    w["payouts"] += 1
                    w["paid"] += ev["net"]
                    if len(a.payouts) >= spec.get("stop_after_payouts", 99) and a.status == "active":
                        a.status, a.reason = "stopped", "stopped after payout"
            a.history = []
            if a.status in DEAD and not a.closed_on:
                a.closed_on = d
    for w in weeks.values():
        w["net"] = w["paid"] - w["fees"]
    res["weeks"] = list(weeks.values())
    res["total"] = {k: sum(w[k] for w in res["weeks"]) for k in ("bought", "passed", "funded", "failed", "payouts", "paid", "fees", "net")}
    res["total"]["days"] = len(live_days)
    res["total"]["uniq_bought"], res["total"]["uniq_passed"] = len(uniq_bought), len(uniq_passed)
    res["total"]["uniq_resolved"] = len(uniq_passed | uniq_done)
    res["total"]["start"] = live_days[0] if live_days else None
    res["accounts"] = [_row(a) for a in open_ + closed[-40:]]
    res["picks"] = [{"sid": s, "firm": f, "profile": p, "family": cat[s]["family"], "market": cat[s]["market"]} for s, f, p in hist[-1]["picks"]]
    res["picked_week"] = hist[-1]["week"]
    return res


def _row(a):
    return {"id": a.id, "sid": a.sid, "firm": a.firm, "profile": a.profile, "family": a.stream.split(":")[0], "market": a.market,
            "opened": a.opened, "status": a.status, "phase": a.phase, "reason": a.reason, "balance": round(a.B, 2),
            "trades": a.trades, "payouts": len(a.payouts), "paid": round(sum(p[2] for p in a.payouts), 2), "fees": a.cost}


def _diff(a, b, wa, wb):
    """Pass rates over distinct account paths (identical copies count once), so the band is not made narrow by
    buying the same strategy several times."""
    lo = hi = None
    na, nb = a.get("uniq_bought", a["bought"]), b.get("uniq_bought", b["bought"])
    pa = a.get("uniq_passed", a["passed"]) / na if na else None
    pb = b.get("uniq_passed", b["passed"]) / nb if nb else None
    if na and nb:
        se = math.sqrt(max(pa * (1 - pa), 0.0) / na + max(pb * (1 - pb), 0.0) / nb)
        lo, hi = pa - pb - 1.96 * se, pa - pb + 1.96 * se
    pass_ = {"a": pa, "b": pb, "lo": lo, "hi": hi, "n_a": na, "n_b": nb,
             "done_a": a.get("uniq_resolved", 0) / na if na else None, "done_b": b.get("uniq_resolved", 0) / nb if nb else None}
    weeks = sorted(set(wa) & set(wb))
    d = np.array([wa[k] - wb[k] for k in weeks])
    net = {"weeks": len(weeks), "mean": float(d.mean()) if len(d) else None, "cum": float(d.sum()) if len(d) else 0.0,
           "lo": None, "hi": None, "cum_series": [float(x) for x in np.cumsum(d)]}
    if len(d) >= 3:
        se = float(d.std(ddof=1)) / math.sqrt(len(d))
        net["lo"], net["hi"] = net["mean"] - 1.96 * se, net["mean"] + 1.96 * se
    return pass_, net


def _ready(a, b):
    """A pass-rate verdict needs enough distinct accounts and most of them finished: fast passes resolve before slow
    failures, so comparing while accounts are still open favours aggressive sizing."""
    done = lambda t: t["uniq_resolved"] / t["uniq_bought"] if t["uniq_bought"] else 0.0
    return (a["uniq_passed"] + b["uniq_passed"] >= 5 and min(a["uniq_bought"], b["uniq_bought"]) >= 10
            and min(done(a), done(b)) >= 0.5)


def verdict(lo, hi):
    if lo is None:
        return "te vroeg"
    return "beter" if lo > 0 else "slechter" if hi < 0 else "nog niet te zeggen"


def compare(books):
    """Is the lab learning? Each playbook against its baseline: difference in pass rate and in net result per week,
    with a 95% band. The verdict on money needs at least three common weeks."""
    by = {b["name"]: b for b in books}
    out = []
    for name, base in COMPARE.items():
        a, b = by.get(name), by.get(base)
        if not a or not b or not a.get("total") or not b.get("total") or not a["total"]["days"] or not b["total"]["days"]:
            continue
        p, n = _diff(a["total"], b["total"], {w["week"]: w["net"] for w in a["weeks"]}, {w["week"]: w["net"] for w in b["weeks"]})
        out.append({"name": name, "label": a["label"], "group": a["group"], "base": base, "base_label": b["label"],
                    "pass": {**p, "verdict": verdict(p["lo"], p["hi"]) if _ready(a["total"], b["total"]) else "te vroeg"},
                    "net": {**n, "verdict": verdict(n["lo"], n["hi"])}})
    return out
