import itertools
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import data
from .config import BANKROLL, COSTS, FIRMS, LAB, MARKETS
from .engine import Account, trading_day

ET = ZoneInfo("America/New_York")
ROOT = Path(__file__).parent
DB = ROOT / "lab_db"
OUT = ROOT / "out" / "lab"
INF = 1e9

GRIDS = {
    "noise_area": {"k": [0.75, 1.0, 1.25, 1.5], "lookback": [10, 14, 20], "step": [30, 60], "vwap": [1, 0]},
    "orb": {"minutes": [5, 15, 30, 60], "first_bar": [0, 1], "target_r": [1, 2, 3, INF], "half_stop": [0, 1]},
    "close_momentum": {"signal": [0, 30, 60], "hold": [30, 60], "stop_mult": [1.5, 2.5, 6.0]},
    "vwap_trend": {"start": [15, 30, 60], "step": [5, 15, 30], "band": [0.0, 0.1, 0.25]},
    "gap": {"min_gap": [0.25, 0.5, 1.0], "fade": [1, 0], "stop_frac": [0.5, 1.0], "exit_min": [60, INF]},
    "reversal": {"at": [30, 60], "k": [0.5, 0.75, 1.0], "stop_k": [0.5, 1.0]},
    "afternoon": {"k": [0.0, 0.25, 0.5], "frac": [0.5, 0.7], "stop_k": [1.0, 3.0]},
}
SOURCES = {
    "noise_area": "Zarattini, Aziz & Barbon (2024)",
    "orb": "Crabel (1990); Zarattini & Aziz (2023)",
    "close_momentum": "Gao et al. (2018); Baltussen et al. (2021)",
    "vwap_trend": "Zarattini & Aziz (2023), VWAP",
    "gap": "Gap fade / gap-and-go",
    "reversal": "Opening drive reversion to VWAP",
    "afternoon": "Afternoon trend continuation",
}


def catalog():
    rows = []
    for market in MARKETS:
        for fam, grid in GRIDS.items():
            for vals in itertools.product(*grid.values()):
                p = dict(zip(grid, vals))
                rows.append({"family": fam, "market": market, "params": p})
    for i, r in enumerate(rows):
        r["sid"] = i
    return rows


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def sessions(df, market):
    spec = MARKETS[market]
    o, c = _minutes(spec["open"]), _minutes(spec["close"])
    n = (c - o) // 5
    et = df.index.tz_convert(ET)
    mins = et.hour * 60 + et.minute
    df = df[(mins >= o) & (mins < c)]
    et = df.index.tz_convert(ET)
    out = {}
    for d, g in df.groupby(et.date):
        slot = ((g.index.tz_convert(ET).hour * 60 + g.index.tz_convert(ET).minute) - o) // 5
        if len(g) < 0.9 * n:
            continue
        a = np.full((n, 5), np.nan)
        a[slot] = g[["o", "h", "l", "c", "v"]].to_numpy()
        a[:, 4] = np.nan_to_num(a[:, 4])
        for t in range(n):
            if np.isnan(a[t, 3]):
                p = a[t - 1, 3] if t else a[~np.isnan(a[:, 3])][0, 0]
                a[t, :4] = p
        out[d] = a
    return out


def simulate(bars, EL, ES, XL, XS, DIST, TR, MAXN, spec):
    o, h, l, c = bars[:, 0], bars[:, 1], bars[:, 2], bars[:, 3]
    P, T = EL.shape
    pos = np.zeros(P, int); ent = np.zeros(P); stop = np.zeros(P); tgt = np.zeros(P)
    dist = np.zeros(P); mae = np.zeros(P); t0 = np.zeros(P, int); cnt = np.zeros(P, int)
    trades = []

    def close(mask, fill, t):
        for i in np.flatnonzero(mask):
            trades.append((i, t0[i], t, pos[i], ent[i], fill[i], dist[i], mae[i]))
        pos[mask] = 0

    for t in range(T):
        if pos.any():
            lo = (pos > 0) & (l[t] <= stop)
            so = (pos < 0) & (h[t] >= stop)
            fill = np.where(pos > 0, np.minimum(o[t], stop), np.maximum(o[t], stop))
            hit = lo | so
            mae = np.where(pos > 0, np.maximum(mae, ent - np.where(hit, fill, l[t])), np.maximum(mae, np.where(hit, fill, h[t]) - ent))
            mae = np.where(pos != 0, mae, 0)
            close(hit, fill, t)
            lt = (pos > 0) & (h[t] >= tgt)
            st = (pos < 0) & (l[t] <= tgt)
            close(lt | st, np.where(pos > 0, np.maximum(o[t], tgt), np.minimum(o[t], tgt)), t)
            rule = ((pos > 0) & XL[:, t]) | ((pos < 0) & XS[:, t]) | ((pos != 0) & (t == T - 1))
            close(rule, np.full(P, c[t]), t)
        if t < T - 1:
            free = (pos == 0) & (cnt < MAXN) & (DIST[:, t] > spec["tick"])
            go = np.where(free & EL[:, t], 1, np.where(free & ES[:, t], -1, 0))
            m = go != 0
            pos[m] = go[m]; ent[m] = c[t]; dist[m] = DIST[m, t]; t0[m] = t; mae[m] = 0; cnt[m] += 1
            stop[m] = c[t] - go[m] * dist[m]
            tgt[m] = c[t] + go[m] * np.minimum(TR[m], INF) * dist[m]
    return trades


def signals(fam, ps, bars, ctx):
    o, h, l, c, v = (bars[:, i] for i in range(5))
    T = len(c)
    m = (np.arange(T) + 1) * 5
    tp = (h + l + c) / 3
    vwap = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1e-9)
    vwap = np.where(np.cumsum(v) > 0, vwap, np.cumsum(c) / np.arange(1, T + 1))
    sig, pc, o0 = ctx["sig"], ctx["pc"], o[0]
    P = len(ps)
    EL = np.zeros((P, T), bool); ES = np.zeros((P, T), bool); XL = np.zeros((P, T), bool); XS = np.zeros((P, T), bool)
    DIST = np.zeros((P, T)); TR = np.full(P, INF); MAXN = np.full(P, 99)
    for i, p in enumerate(ps):
        if fam == "noise_area":
            prof = ctx["prof"].get(p["lookback"])
            if prof is None:
                continue
            chk = (m % p["step"] == 0) & (m >= 30)
            ub = max(o0, pc) * (1 + p["k"] * prof)
            lb = min(o0, pc) * (1 - p["k"] * prof)
            up = np.maximum(ub, vwap) if p["vwap"] else ub
            dn = np.minimum(lb, vwap) if p["vwap"] else lb
            EL[i] = chk & (c > up); ES[i] = chk & (c < dn); XL[i] = chk & (c < up); XS[i] = chk & (c > dn)
            DIST[i] = c * sig
        elif fam == "orb":
            n = p["minutes"] // 5
            rh, rl = h[:n].max(), l[:n].min()
            t = np.arange(T)
            if p["first_bar"]:
                d = np.sign(c[n - 1] - o0)
                EL[i] = (t == n - 1) & (d > 0); ES[i] = (t == n - 1) & (d < 0)
            else:
                EL[i] = (t >= n) & (c > rh); ES[i] = (t >= n) & (c < rl)
            dl, ds = c - rl, rh - c
            DIST[i] = np.where(EL[i], dl, ds) * (0.5 if p["half_stop"] else 1.0)
            TR[i] = p["target_r"]; MAXN[i] = 1
        elif fam == "close_momentum":
            te = T - p["hold"] // 5 - 1
            ref = c[te] if p["signal"] == 0 else c[p["signal"] // 5 - 1]
            avg = ctx["last"].get(p["hold"])
            if avg is None or te < 0:
                continue
            d = np.sign(ref / pc - 1)
            EL[i, te] = d > 0; ES[i, te] = d < 0
            DIST[i, te] = p["stop_mult"] * avg * c[te]; MAXN[i] = 1
        elif fam == "vwap_trend":
            chk = (m >= p["start"]) & (m % p["step"] == 0)
            EL[i] = chk & (c > vwap * (1 + p["band"] * sig)); ES[i] = chk & (c < vwap * (1 - p["band"] * sig))
            XL[i] = chk & (c < vwap); XS[i] = chk & (c > vwap)
            DIST[i] = c * sig
        elif fam == "gap":
            gap = o0 - pc
            if abs(gap) <= p["min_gap"] * sig * pc:
                continue
            d = -np.sign(gap) if p["fade"] else np.sign(gap)
            EL[i, 0] = d > 0; ES[i, 0] = d < 0
            DIST[i, 0] = p["stop_frac"] * abs(gap)
            TR[i] = abs(c[0] - pc) / DIST[i, 0] if p["fade"] else 2.0
            XL[i] = XS[i] = m >= p["exit_min"]; MAXN[i] = 1
        elif fam == "reversal":
            te = p["at"] // 5 - 1
            mv = c[te] / o0 - 1
            if abs(mv) <= p["k"] * sig:
                continue
            EL[i, te] = mv < 0; ES[i, te] = mv > 0
            XL[i] = c >= vwap; XS[i] = c <= vwap
            DIST[i, te] = p["stop_k"] * sig * c[te]; MAXN[i] = 1
        elif fam == "afternoon":
            te = int(p["frac"] * T) - 1
            mv = c[te] / o0 - 1
            if abs(mv) <= p["k"] * sig or mv == 0:
                continue
            EL[i, te] = mv > 0; ES[i, te] = mv < 0
            DIST[i, te] = p["stop_k"] * sig * c[te]; MAXN[i] = 1
    return EL, ES, XL, XS, DIST, TR, MAXN


def context(hist):
    if len(hist) < LAB["history_days"] or hist[-1] is None:
        return None
    moves = [np.abs(a[:, 3] / a[0, 0] - 1) for a in hist]
    prof = {L: np.mean(moves[-L:], axis=0) for L in GRIDS["noise_area"]["lookback"] if len(moves) >= L}
    sig = float(np.mean([x[-1] for x in moves[-LAB["history_days"]:]]))
    last = {k: float(np.mean([abs(a[-1, 3] / a[-k // 5 - 1, 3] - 1) for a in hist[-20:]])) for k in (30, 60)}
    return {"sig": sig, "prof": prof, "last": last, "pc": float(hist[-1][-1, 3])}


def run_sessions(cat, bars_by_market, done, now):
    by_key = defaultdict(list)
    for r in cat:
        by_key[(r["market"], r["family"])].append(r)
    rows, last = [], dict(done)
    for market, df in bars_by_market.items():
        spec = MARKETS[market]
        slip = COSTS["slippage_ticks"] * spec["tick"]
        comm = (COSTS["commission_rt_micro"] if spec["micro"] else COSTS["commission_rt_mini"]) / spec["pv"]
        sess = sessions(df, market)
        end = timedelta(minutes=_minutes(spec["close"]) + 10)
        days = sorted(d for d in sess if datetime.combine(d, datetime.min.time(), ET) + end <= now)
        hist = []
        for d in days:
            ctx = context(hist)
            if ctx and (market not in done or d.isoformat() > done[market]):
                for fam in GRIDS:
                    strat = by_key[(market, fam)]
                    sigs = signals(fam, [r["params"] for r in strat], sess[d], ctx)
                    for i, t0, t1, dr, en, ex, dist, mae in simulate(sess[d], *sigs, spec):
                        pts = dr * (ex - en) - 2 * slip
                        rows.append((strat[i]["sid"], d.isoformat(), int(t0), int(t1), int(dr), float(en), float(ex),
                                     float(dist), float((pts - comm) / dist), float((mae + slip) / dist)))
                last[market] = d.isoformat()
            hist.append(sess[d])
    cols = ["sid", "day", "t_in", "t_out", "dir", "entry", "exit", "dist", "r", "mae_r"]
    return pd.DataFrame(rows, columns=cols), last


def accounts(trades, cat, live_start):
    trades = trades[trades["day"] >= live_start].sort_values(["sid", "day", "t_in"])
    last_day = date.fromisoformat(trades["day"].max()) if len(trades) else None
    recs = zip(trades["sid"].tolist(), trades["day"].tolist(), trades["dist"].tolist(), trades["r"].tolist(), trades["mae_r"].tolist())
    econ = {}
    for sid, tr in itertools.groupby(recs, key=lambda x: x[0]):
        r = cat[sid]
        spec = MARKETS[r["market"]]
        stream = f"{r['family']}:{r['market']}"
        per_day = [(d, [x[2:] for x in g]) for d, g in itertools.groupby(tr, key=lambda x: x[1])]
        for firm, f in FIRMS.items():
            e = {"attempts": 0, "passed": 0, "payouts": 0, "paid": 0.0, "fees": 0.0, "blown": 0, "expired": 0, "active": 0}
            a = None
            for d, day_trades in per_day + [(last_day.isoformat(), None)]:
                dd = date.fromisoformat(d)
                if a is not None:
                    _housekeep(a, dd, f, e)
                if day_trades is None:
                    break
                if a is None or a.status in ("failed", "expired", "graduated"):
                    a = Account.new("L", firm, stream, dd, dict(LAB["risk"]))
                    a.next_rebill = (dd + timedelta(days=f.get("rebill_days", 30))).isoformat()
                    e["attempts"] += 1
                    e["fees"] += f["eval_price"]
                for t in day_trades:
                    _trade(a, *t, spec)
                for ev in a.settle(dd):
                    if ev["type"] == "pass":
                        e["passed"] += 1
                    elif ev["type"] == "payout":
                        e["payouts"] += 1
                        e["paid"] += ev["net"]
                a.history = []
                if a.status == "failed":
                    e["blown"] += 1
            e["active"] = int(a is not None and a.status in ("active", "pending"))
            econ[(sid, firm)] = e
    return econ


def _housekeep(a, dd, f, e):
    if a.status == "pending":
        a.activate(dd)
        e["fees"] += f["activation"]
    if a.status != "active":
        return
    if a.phase == "eval" and "access_days" in f and dd >= date.fromisoformat(a.opened) + timedelta(days=f["access_days"]):
        a.status = "expired"
        e["expired"] += 1
        return
    while "rebill_days" in f and a.phase == "eval" and dd.isoformat() >= a.next_rebill:
        e["fees"] += f["eval_price"]
        a.next_rebill = (date.fromisoformat(a.next_rebill) + timedelta(days=f["rebill_days"])).isoformat()
    if a.B - a.floor() < BANKROLL["min_room"]:
        a.status = "failed"
        e["blown"] += 1


def _trade(a, dist, r, mae_r, spec):
    if a.status != "active" or a.dll_hit:
        return
    slip = COSTS["slippage_ticks"] * spec["tick"]
    comm = COSTS["commission_rt_micro"] if spec["micro"] else COSTS["commission_rt_mini"]
    floor = a.floor()
    risk = min(a.risk[a.phase], 0.8 * (a.B - floor))
    dll = a.rules.get("dll")
    if dll:
        risk = min(risk, 0.8 * (dll + a.day_pnl))
    n = min(int(risk // ((dist + slip) * spec["pv"] + comm)), a.max_contracts())
    if n < 1:
        return
    a.traded_today = True
    a.trades += 1
    worst = mae_r * dist * spec["pv"] * n
    if a.B - worst <= floor:
        a.day_pnl += floor - a.B
        a.B = floor
        a.status, a.reason = "failed", "max loss limit"
        return
    if dll and a.day_pnl - worst <= -dll:
        a.B += -dll - a.day_pnl
        a.day_pnl, a.dll_hit = -dll, True
        return
    pnl = r * dist * spec["pv"] * n
    a.B += pnl
    a.day_pnl += pnl


def stats(trades, cat, live_start, econ):
    g = trades.assign(fwd=trades["day"] >= live_start)
    agg = g.groupby(["sid", "fwd"])["r"].agg(["count", "mean", "std"]).unstack(fill_value=0)
    rows = []
    for r in cat:
        sid = r["sid"]
        get = lambda k, fwd: float(agg[(k, fwd)].get(sid, 0) or 0) if (k, fwd) in agg.columns else 0.0
        n_f, m_f, s_f = get("count", True), get("mean", True), get("std", True)
        n_d, m_d = get("count", False), get("mean", False)
        se = max(s_f, 0.5) / math.sqrt(n_f) if n_f else 1.0
        p = 0.5 * math.erfc((m_f / se) / math.sqrt(2)) if n_f else 1.0
        post = m_f * n_f / (n_f + 20) if n_f else 0.0
        rows.append({**r, "n_disc": int(n_d), "mean_disc": round(m_d, 4), "n_fwd": int(n_f), "mean_fwd": round(m_f, 4),
                     "p": p, "post": round(post, 4),
                     "econ": {f: econ.get((sid, f)) for f in FIRMS}})
    eligible = sorted((x for x in rows if x["n_fwd"] >= LAB["min_forward"]), key=lambda x: x["p"])
    m = len(rows)
    cut = 0
    for k, x in enumerate(eligible, 1):
        if x["p"] <= LAB["fdr_q"] * k / m:
            cut = k
    for k, x in enumerate(eligible, 1):
        x["promoted"] = k <= cut and x["mean_fwd"] > 0 and x["mean_disc"] > 0
    return rows


def summarize(rows, trades, live_start, now):
    fam = defaultdict(lambda: {"n": 0, "sum": 0.0, "strategies": 0, "positive": 0})
    for x in rows:
        f = fam[x["family"]]
        f["strategies"] += 1
        n = x["n_disc"] + x["n_fwd"]
        f["n"] += n
        f["sum"] += x["mean_disc"] * x["n_disc"] + x["mean_fwd"] * x["n_fwd"]
        f["positive"] += (x["mean_fwd"] if x["n_fwd"] else x["mean_disc"]) > 0
    ranked = sorted(rows, key=lambda x: (x["n_fwd"] < 10, x["p"] if x["n_fwd"] >= 10 else -x["mean_disc"] * math.sqrt(x["n_disc"] or 1)))
    econ_tot = defaultdict(lambda: defaultdict(float))
    for x in rows:
        for f, e in x["econ"].items():
            for k, v in (e or {}).items():
                econ_tot[f][k] += v

    def slim(x):
        return {"family": x["family"], "market": x["market"], "params": x["params"], "n_disc": x["n_disc"],
                "mean_disc": x["mean_disc"], "n_fwd": x["n_fwd"], "mean_fwd": x["mean_fwd"], "p": round(x["p"], 4),
                "post": x["post"], "promoted": x.get("promoted", False), "econ": x["econ"]}
    return {
        "generated": now.isoformat(), "live_start": live_start, "strategies": len(rows),
        "shadow_accounts": int(sum(e["active"] for e in econ_tot.values())),
        "trades_total": int(len(trades)), "trades_fwd": int((trades["day"] >= live_start).sum()),
        "promoted": [slim(x) for x in rows if x.get("promoted")],
        "leaders": [slim(x) for x in ranked[:25]],
        "families": {k: {"strategies": v["strategies"], "trades": v["n"], "mean": round(v["sum"] / v["n"], 4) if v["n"] else 0,
                         "positive": v["positive"], "source": SOURCES[k]} for k, v in fam.items()},
        "economics": {f: {k: round(v, 2) for k, v in e.items()} for f, e in econ_tot.items()},
        "markets": sorted(MARKETS),
    }


def main():
    now = datetime.now(timezone.utc)
    DB.mkdir(parents=True, exist_ok=True)
    (DB / "trades").mkdir(exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    state_f = DB / "state.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {"live_start": trading_day(now).isoformat(), "done": {}}
    cat = catalog()
    pd.DataFrame([{**{k: r[k] for k in ("sid", "family", "market")}, "params": json.dumps(r["params"])} for r in cat]).to_parquet(DB / "strategies.parquet", index=False)
    bars = {m: data.load(m) for m in MARKETS}
    new, state["done"] = run_sessions(cat, bars, state["done"], now)
    for d, part in new.groupby("day"):
        f = DB / "trades" / f"{d}.parquet"
        if f.exists():
            part = pd.concat([pd.read_parquet(f), part]).drop_duplicates(["sid", "day", "t_in"])
        part.to_parquet(f, index=False)
    state_f.write_text(json.dumps(state))
    files = sorted((DB / "trades").glob("*.parquet"))
    trades = pd.concat([pd.read_parquet(f) for f in files]) if files else pd.DataFrame(columns=new.columns)
    econ = accounts(trades, cat, state["live_start"])
    rows = stats(trades, cat, state["live_start"], econ)
    (OUT / "summary.json").write_text(json.dumps(summarize(rows, trades, state["live_start"], now), separators=(",", ":")))
    print(f"lab ok: {len(cat)} strategies, {len(new)} new trades, {len(trades)} total")


if __name__ == "__main__":
    main()
