import math

import numpy as np

from .config import BANKROLL, FIRMS, LEARN, RISK_GRID


class Learner:
    def __init__(self, streams):
        self.trades = {s: [] for s in streams}
        self.days = {s: set() for s in streams}
        self.open = {}

    def shadow(self, stream, events, ts, day, cost_fn):
        for ev in events:
            if ev["type"] == "enter":
                self.open[stream] = ev
            elif ev["type"] == "exit" and stream in self.open:
                e = self.open.pop(stream)
                dist = abs(e["price"] - e["stop"])
                if dist <= 0:
                    continue
                slip, comm = cost_fn()
                gross = e["dir"] * (ev["price"] - e["price"])
                r = (gross - 2 * slip - comm) / dist
                self.trades[stream].append({"ts": ts, "day": day, "r": r, "dir": e["dir"], "reason": ev["reason"]})
                self.days[stream].add(day)

    def posterior(self, stream):
        rs = np.array([t["r"] for t in self.trades[stream]])
        n, n0 = len(rs), LEARN["prior_trades"]
        sd = float(rs.std(ddof=1)) if n > 2 else 1.0
        mean = float(rs.sum() / (n + n0))
        se = max(sd, 0.5) / math.sqrt(n + n0)
        p = 0.5 * (1 + math.erf(mean / se / math.sqrt(2)))
        tpd = n / max(len(self.days[stream]), 1) if n else 1.0
        retired = n >= LEARN["retire_after"] and p < LEARN["retire_p"]
        return {"n": n, "mean": mean, "raw_mean": float(rs.mean()) if n else 0.0, "se": se, "p_edge": p,
                "trades_per_day": tpd, "retired": retired}

    def choose_stream(self, firm, accounts, rng):
        active = [a for a in accounts if a.status in ("active", "pending")]
        cap = max(1, int(BANKROLL["max_stream_share"] * (len(active) + 1)))
        busy = {a.stream for a in active if a.firm == firm and a.phase == "eval"}
        best, best_s = None, -1e9
        for stream in self.trades:
            post = self.posterior(stream)
            if post["retired"] or stream in busy or sum(a.stream == stream for a in active) >= cap:
                continue
            draw = rng.normal(post["mean"], post["se"])
            if draw > best_s:
                best, best_s = stream, draw
        return best

    def day_sampler(self, stream, rng, n):
        post = self.posterior(stream)
        rs = np.array([t["r"] for t in self.trades[stream]])
        k = max(1, round(post["trades_per_day"]))
        if len(rs) >= 30:
            pool = rs - rs.mean() + post["mean"]
            return pool[rng.integers(0, len(pool), size=(n, k))].sum(axis=1)
        p = (1 + max(min(post["mean"], 0.9), -0.9)) / 2
        return np.where(rng.random((n, k)) < p, 1.0, -1.0).sum(axis=1)

    def sizing(self, firm, stream, seed=7, n=3000):
        best = None
        for re in RISK_GRID["eval"]:
            for rf in RISK_GRID["funded"]:
                ev, pp, pay = simulate(firm, lambda rng, m: self.day_sampler(stream, rng, m), re, rf, n, seed)
                if best is None or ev > best["ev"]:
                    best = {"eval": re, "funded": rf, "ev": ev, "pass": pp, "payout": pay}
        return best


def simulate(firm, sampler, re, rf, n, seed, max_days=120):
    f = FIRMS[firm]
    rng = np.random.default_rng(seed)
    B = np.zeros(n); peak = np.zeros(n); best = np.zeros(n)
    alive = np.ones(n, bool); passed = np.zeros(n, bool); days = np.zeros(n)
    lock = f.get("eval_lock", f.get("lock", 0.0))
    limit = 21 if firm == "apex" else max_days
    for d in range(limit):
        live = alive & ~passed
        if not live.any():
            break
        pnl = re * sampler(rng, n)
        B = np.where(live, B + pnl, B)
        best = np.where(live, np.maximum(best, pnl), best)
        peak = np.where(live, np.maximum(peak, B), peak)
        days += live
        floor = np.minimum(peak - f["mll"], lock)
        alive &= ~(live & (B <= floor))
        ok = B >= f["target"]
        if firm == "topstep":
            ok &= best < f["consistency"] * B
        passed |= live & alive & ok
    if firm == "topstep":
        cost = f["eval_price"] * np.ceil(np.maximum(days, 1) / 21) + passed * f["activation"]
    else:
        cost = np.full(n, f["eval_price"])
    pay = funded(firm, sampler, rf, n, rng, max_days)
    ev = float((passed * pay - cost).mean())
    return ev, float(passed.mean()), float(pay.mean())


def funded(firm, sampler, rf, n, rng, max_days):
    f = FIRMS[firm]
    B = np.zeros(n); peak = np.zeros(n); wins = np.zeros(n); k = np.zeros(n, int)
    cyc = np.zeros(n); cbest = np.zeros(n); paid = np.zeros(n); alive = np.ones(n, bool)
    for d in range(max_days):
        if not alive.any():
            break
        pnl = rf * sampler(rng, n)
        B = np.where(alive, B + pnl, B)
        peak = np.where(alive, np.maximum(peak, B), peak)
        cyc += pnl * alive
        cbest = np.where(alive, np.maximum(cbest, pnl), cbest)
        wins += alive & (pnl >= f["win_day"])
        if firm == "topstep":
            floor = np.where(k > 0, 0.0, np.minimum(peak - f["mll"], 0.0))
            alive &= B > floor
            amt = np.minimum(f["payout_cap"], f["payout_frac"] * B)
            ok = alive & (wins >= f["win_days"]) & (amt >= f["payout_min"]) & ((k == 0) | (cyc > 0))
        else:
            floor = np.minimum(peak - f["mll"], f["lock"])
            alive &= B > floor
            cap = np.array(f["ladder"])[np.minimum(k, 5)]
            amt = np.minimum(cap, B - f["safety_net"])
            ok = alive & (wins >= f["win_days"]) & (B >= f["min_balance"]) & (cbest < f["consistency"] * cyc) & (amt >= f["payout_min"])
        paid += np.where(ok, amt * f["funded_split"], 0)
        B -= np.where(ok, amt, 0)
        k += ok
        wins = np.where(ok, 0, wins); cyc = np.where(ok, 0, cyc); cbest = np.where(ok, 0, cbest)
        if firm == "apex":
            alive &= k < len(f["ladder"])
    return paid
