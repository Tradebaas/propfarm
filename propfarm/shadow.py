import itertools
from datetime import date, timedelta

import pandas as pd

from .config import BANKROLL, FIRMS, LAB, MARKETS
from .engine import Account, commission, fees, slippage

DEAD = ("failed", "expired", "graduated")
ACCOUNT_COLS = ["sid", "firm", "profile", "attempt", "opened", "status", "phase", "passed_on", "funded_on", "closed_on", "reason",
                "balance", "trades", "days_traded", "payouts", "paid", "fees", "trade_costs", "stake", "pnl", "days_to_pass", "funded_days"]
PAYOUT_COLS = ["sid", "firm", "profile", "attempt", "day", "gross", "net"]
TRAIL_COLS = ["sid", "firm", "profile", "attempt", "day", "balance", "day_pnl", "win_days", "cycle", "payouts"]


def run(trades, cat, live_start, backtest=False):
    start = {s["sid"]: max(live_start, s["born"]) for s in cat}
    live = trades["day"] >= trades["sid"].map(start)
    t = trades[~live if backtest else live].sort_values(["sid", "day", "t_in"])
    last_day = t["day"].max() if len(t) else live_start
    recs = zip(*(t[c].tolist() for c in ("sid", "day", "dist", "r", "cost_r", "mae_r")))
    rows, pays, trail = [], [], []
    for sid, tr in itertools.groupby(recs, key=lambda x: x[0]):
        s = cat[sid]
        stream = f"{s['family']}:{s['market']}"
        retired = None if backtest else s["retired"]
        end = retired or last_day
        per_day = [(d, [x[2:] for x in g]) for d, g in itertools.groupby(tr, key=lambda x: x[1])]
        for firm, f in FIRMS.items():
            for profile, risk in LAB["profiles"].items():
                a, attempt, prev = None, 0, ""
                for d, day_trades in per_day + [(end, None)]:
                    dd = date.fromisoformat(d)
                    if a is not None and d > prev:
                        _housekeep(a, dd, f)
                    if day_trades is None:
                        break
                    if a is None or a.status in DEAD:
                        if a is not None:
                            rows.append(_row(a, sid, profile, attempt, end))
                        attempt += 1
                        a = Account.new("L", firm, stream, dd, dict(risk))
                        a.cost, a.passed_on, a.stake, a.pnl = f["eval_price"], None, 0.0, 0.0
                        a.next_rebill = (dd + timedelta(days=f.get("rebill_days", 30))).isoformat()
                    for x in day_trades:
                        _trade(a, *x)
                    funded, day_pnl = a.phase == "funded", a.day_pnl
                    for ev in a.settle(dd):
                        if ev["type"] == "pass":
                            a.passed_on = d
                        elif ev["type"] == "payout":
                            pays.append((sid, firm, profile, attempt, d, ev["gross"], ev["net"]))
                    if funded:
                        trail.append((sid, firm, profile, attempt, d, round(a.B, 2), round(day_pnl, 2), a.win_days, round(a.cycle, 2), len(a.payouts)))
                    a.history = []
                    if a.status in DEAD and not a.closed_on:
                        a.closed_on = d
                    prev = d
                if retired and a.status not in DEAD:
                    a.status, a.reason, a.closed_on = "stopped", "strategy retired", retired
                rows.append(_row(a, sid, profile, attempt, end))
    return pd.DataFrame(rows, columns=ACCOUNT_COLS), pd.DataFrame(pays, columns=PAYOUT_COLS), pd.DataFrame(trail, columns=TRAIL_COLS)


def _row(a, sid, profile, attempt, end):
    days = lambda x, y: (date.fromisoformat(y) - date.fromisoformat(x)).days
    return (sid, a.firm, profile, attempt, a.opened, a.status, a.phase, a.passed_on, a.funded_on, a.closed_on, a.reason,
            round(a.B, 2), a.trades, a.days_traded, len(a.payouts), round(sum(p[2] for p in a.payouts), 2), a.cost,
            round(a.trade_costs, 2), round(a.stake, 2), round(a.pnl, 2),
            days(a.opened, a.passed_on) if a.passed_on else None, days(a.funded_on, a.closed_on or end) if a.funded_on else None)


def _housekeep(a, dd, f):
    if a.status == "pending":
        a.activate(dd)
        a.cost += f["activation"]
    if a.status != "active":
        return
    if a.phase == "eval" and "access_days" in f and dd >= date.fromisoformat(a.opened) + timedelta(days=f["access_days"]):
        a.status, a.reason, a.closed_on = "expired", "30-day access ended", dd.isoformat()
        return
    while "rebill_days" in f and a.phase == "eval" and dd.isoformat() >= a.next_rebill:
        a.cost += f["eval_price"]
        a.next_rebill = (date.fromisoformat(a.next_rebill) + timedelta(days=f["rebill_days"])).isoformat()
    if a.B - a.floor() < BANKROLL["min_room"]:
        a.status, a.closed_on = "failed", dd.isoformat()
        a.reason = "no room left above max loss"


def _trade(a, dist, r, cost_r, mae_r):
    if a.status != "active" or a.dll_hit:
        return
    spec = MARKETS[a.market]
    slip = 2 * slippage(a.market) * spec["pv"]
    floor = a.floor()
    risk = min(a.risk[a.phase], 0.8 * (a.B - floor))
    dll = a.dll()
    if dll:
        risk = min(risk, 0.8 * (dll + a.day_pnl))
    n = min(int(risk // (dist * spec["pv"] + slip + commission(a.market, a.firm))), a.max_contracts())
    if n < 1:
        return
    cost = slip * n + fees(a.market, a.firm, n)
    a.traded_today = True
    a.trades += 1
    a.trade_costs += cost
    a.stake += dist * spec["pv"] * n + cost
    worst = mae_r * dist * spec["pv"] * n
    if a.B - worst <= floor:
        pnl = floor - a.B
        a.status, a.reason = "failed", "max loss limit"
    elif dll and a.day_pnl - worst <= -dll:
        pnl = -dll - a.day_pnl
        a.dll_hit = True
    else:
        pnl = (r + cost_r) * dist * spec["pv"] * n - cost
    a.B += pnl
    a.day_pnl += pnl
    a.pnl += pnl
