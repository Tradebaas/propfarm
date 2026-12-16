import hashlib
import itertools
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import analysis, data, money, playbook, shadow
from .config import LAB, MARKETS, REGIMES, STORE
from .engine import commission, slippage, trading_day
from .families import CATEGORY, INF, SPACE, Frame, signals

ET = ZoneInfo("America/New_York")
DB = STORE / "lab"
COLS = ["sid", "day", "t_in", "t_out", "dir", "entry", "exit", "dist", "r", "cost_r", "mae_r", "mfe_r", "rvol"]
DOW = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
LMH = ["low", "normal", "high"]
DAY_DIMS = ["trend", "vol", "volume", "gap", "vix", "sentiment", "dow", "phase"]
ERRORS = {}


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def sessions(df, market):
    spec = MARKETS[market]
    o, c = _minutes(spec["open"]), _minutes(spec["close"])
    n = (c - o) // 5
    et = df.index.tz_convert(ET)
    mins = np.asarray(et.hour * 60 + et.minute)
    keep = (mins >= o) & (mins < c)
    vals, dates, mins = df[["o", "h", "l", "c", "v"]].to_numpy()[keep], np.asarray(et.date)[keep], mins[keep]
    out = {}
    for d in np.unique(dates):
        idx = dates == d
        if idx.sum() < 0.9 * n:
            continue
        a = np.full((n, 5), np.nan)
        a[(mins[idx] - o) // 5] = vals[idx]
        a[:, 4] = np.nan_to_num(a[:, 4])
        for t in range(n):
            if np.isnan(a[t, 3]):
                a[t, :4] = a[t - 1, 3] if t else a[~np.isnan(a[:, 3])][0, 0]
        out[d] = a
    return out


def b3(v, lo, hi, labels):
    if v is None or v != v:
        return None
    return labels[0] if v <= lo else labels[1] if v <= hi else labels[2]


def context(hist):
    if len(hist) < LAB["history_days"]:
        return None
    h = hist[-20:]
    moves = [np.abs(a[:, 3] / a[0, 0] - 1) for a in h[-LAB["history_days"]:]]
    closes = np.array([a[-1, 3] for a in h])
    ranges = np.array([a[:, 1].max() - a[:, 2].min() for a in h])
    rel = ranges / np.array([a[0, 0] for a in h])
    vols = np.array([a[:, 4].sum() for a in h])
    return {
        "sig": float(np.mean([x[-1] for x in moves])), "prof": {LAB["history_days"]: np.mean(moves, axis=0)},
        "last": {k: float(np.mean([abs(a[-1, 3] / a[-k // 5 - 1, 3] - 1) for a in h])) for k in (30, 60)},
        "pc": float(closes[-1]), "prev": h[-1], "ranges": ranges[-7:],
        "cumvol": np.mean([np.cumsum(a[:, 4]) for a in h[-LAB["history_days"]:]], axis=0),
        "range": float(rel.mean()), "volume": float(vols.mean()),
        "ante": {
            "trend": float((closes[-1] - closes.mean()) / closes.std()) if closes.std() else 0.0,
            "ret5": float(closes[-1] / closes[-6] - 1),
            "vol_ratio": float(rel[-5:].mean() / rel.mean()),
            "volume_ratio": float(vols[-1] / vols.mean()) if vols.mean() else None,
        },
    }


def calendar(d):
    bdays = list(pd.bdate_range(d.replace(day=1), d + pd.offsets.MonthEnd(0)).date)
    i = bdays.index(d) if d in bdays else 3
    third_friday = [x for x in bdays if x.weekday() == 4][2]
    return {"dow": DOW[d.weekday()], "month": d.month, "phase": "start" if i < 3 else "end" if i >= len(bdays) - 3 else "mid",
            "opex": tuple(d.isocalendar())[:2] == tuple(third_friday.isocalendar())[:2]}


def vix_at(vix, day):
    past = vix[vix.index < day]
    if not len(past):
        return {"vix": None, "vix_ratio": None}
    return {"vix": float(past.iloc[-1]), "vix_ratio": float(past.iloc[-1] / past.iloc[-20:].mean())}


def buckets(ante, vix_ratio, gap=None):
    R = REGIMES
    return {"trend": b3(ante["trend"], *R["trend"], ["down", "flat", "up"]), "vol": b3(ante["vol_ratio"], *R["ratio"], LMH),
            "volume": b3(ante["volume_ratio"], *R["ratio"], LMH),
            "gap": b3(None if gap is None else abs(gap), *R["gap"], ["small", "medium", "large"]),
            "vix": b3(vix_ratio, *R["vix"], ["falling", "stable", "rising"]),
            "sentiment": b3(ante.get("spx_trend"), *R["trend"], ["risk_off", "neutral", "risk_on"])}


def frames(bars, vix, now):
    out, current, spx = {}, {}, {}
    for market in sorted(bars, key=lambda m: m != "MES"):
        spec = MARKETS[market]
        sess = sessions(bars[market], market)
        end = timedelta(minutes=_minutes(spec["close"]) + 10)
        hist, rows = [], []
        for d in sorted(sess):
            if datetime.combine(d, datetime.min.time(), ET) + end > now:
                break
            a, ctx, day = sess[d], context(hist), d.isoformat()
            if ctx:
                v = vix_at(vix, day)
                if market == "MES":
                    spx[day] = ctx["ante"]["trend"]
                ante = {**ctx["ante"], "spx_trend": spx.get(day)}
                gap = (a[0, 0] / ctx["pc"] - 1) / ctx["sig"]
                regime = {**buckets(ante, v["vix_ratio"], gap), **calendar(d)}
                ctx.update(ante=ante, vix_ratio=v["vix_ratio"])
                span = max(a[:, 1].max() - a[:, 2].min(), spec["tick"])
                row = {"market": market, "day": day, **ante, "sig": ctx["sig"], "gap": gap, **v,
                       **{f"b_{k}" if k in DAY_DIMS else k: x for k, x in regime.items()},
                       "post_ret": (a[-1, 3] / a[0, 0] - 1) / ctx["sig"], "post_range": span / a[0, 0] / ctx["range"],
                       "post_eff": abs(a[-1, 3] - a[0, 0]) / span, "post_volume": a[:, 4].sum() / ctx["volume"] if ctx["volume"] else None}
                rows.append((day, a, ctx, regime, row))
            hist.append(a)
        out[market] = rows
        ctx = context(hist)
        if ctx:
            v = vix_at(vix, trading_day(now).isoformat())
            if market == "MES":
                spx["now"] = ctx["ante"]["trend"]
            ante = {**ctx["ante"], "spx_trend": spx.get("now")}
            current[market] = {"ret5": ante["ret5"], "vix_level": v["vix"], **buckets(ante, v["vix_ratio"])}
    return out, current


def simulate(bars, res, tick):
    o, h, l, c = bars[:, 0], bars[:, 1], bars[:, 2], bars[:, 3]
    EL, ES, XL, XS, DIST = (np.array([r[i] for r in res]) for i in range(5))
    TR, MAXN = np.array([r[5] for r in res], float), np.array([r[6] for r in res])
    P, T = EL.shape
    pos, t0, cnt = np.zeros(P, int), np.zeros(P, int), np.zeros(P, int)
    ent, stop, tgt, dist, mae, mfe = (np.zeros(P) for _ in range(6))
    trades = []

    def close(mask, fill, t):
        for i in np.flatnonzero(mask):
            trades.append((i, int(t0[i]), t, int(pos[i]), float(ent[i]), float(fill[i]), float(dist[i]), float(mae[i]), float(mfe[i])))
        pos[mask] = 0

    for t in range(T):
        if pos.any():
            hit = ((pos > 0) & (l[t] <= stop)) | ((pos < 0) & (h[t] >= stop))
            fill = np.where(pos > 0, np.minimum(o[t], stop), np.maximum(o[t], stop))
            low, high = np.where(hit, fill, l[t]), np.where(hit, fill, h[t])
            mae = np.where(pos > 0, np.maximum(mae, ent - low), np.where(pos < 0, np.maximum(mae, high - ent), 0))
            mfe = np.where(pos > 0, np.maximum(mfe, high - ent), np.where(pos < 0, np.maximum(mfe, ent - low), 0))
            close(hit, fill, t)
            close(((pos > 0) & (h[t] >= tgt)) | ((pos < 0) & (l[t] <= tgt)), np.where(pos > 0, np.maximum(o[t], tgt), np.minimum(o[t], tgt)), t)
            close(((pos > 0) & XL[:, t]) | ((pos < 0) & XS[:, t]) | ((pos != 0) & (t == T - 1)), np.full(P, c[t]), t)
        if t < T - 1:
            free = (pos == 0) & (cnt < MAXN) & (DIST[:, t] > tick)
            go = np.where(free & EL[:, t], 1, np.where(free & ES[:, t], -1, 0))
            m = go != 0
            pos[m], ent[m], dist[m], t0[m], mae[m], mfe[m] = go[m], c[t], DIST[m, t], t, 0, 0
            cnt[m] += 1
            stop[m] = c[t] - go[m] * dist[m]
            tgt[m] = c[t] + go[m] * np.minimum(TR[m], INF) * dist[m]
    return trades


def day_trades(strats, market, day, a, ctx, regime):
    spec = MARKETS[market]
    S = Frame(a, ctx, regime, spec["tick"])
    live = []
    for s in strats:
        try:
            r = signals(s["family"], s["params"], S)
        except Exception as e:
            ERRORS[s["family"]] = f"{type(e).__name__}: {e}"
            r = None
        if r is not None:
            live.append((s["sid"], r))
    if not live:
        return []
    slip = slippage(market)
    cost = 2 * slip + commission(market) / spec["pv"]
    return [(live[i][0], day, t0, t1, dr, en, ex, dist, (dr * (ex - en) - cost) / dist, cost / dist, (mae + slip) / dist, mfe / dist, float(S.rvol[t0]))
            for i, t0, t1, dr, en, ex, dist, mae, mfe in simulate(a, [r for _, r in live], spec["tick"])]


def key(s):
    return (s["family"], s["market"], json.dumps(s["params"], sort_keys=True))


def zscores(rows, sids, days):
    pos, col = {s: i for i, s in enumerate(sids)}, {d: i for i, d in enumerate(days)}
    D = np.zeros((len(sids), len(days)))
    for r in rows:
        if r[0] in pos and r[1] in col:
            D[pos[r[0]], col[r[1]]] += r[8]
    sd = D.std(axis=1)
    return np.where(sd[:, None] > 0, (D - D.mean(axis=1)[:, None]) / np.where(sd > 0, sd, 1)[:, None], np.nan)


def novel(z, Z):
    if np.isnan(z).any():
        return False
    return not len(Z) or float((np.array(Z) @ z).max()) / len(z) < LAB["max_corr"]


def genesis(fr, born, rng):
    cat = []
    for market, rows in fr.items():
        cands = [{"sid": i, "family": f, "market": market, "params": dict(zip(g, vals))}
                 for i, (f, g, vals) in enumerate((f, g, v) for f, g in SPACE.items() for v in itertools.product(*g.values()))]
        tr = [t for day, a, ctx, regime, _ in rows for t in day_trades(cands, market, day, a, ctx, regime)]
        Zc = zscores(tr, [c["sid"] for c in cands], [r[0] for r in rows])
        n = np.bincount([t[0] for t in tr], minlength=len(cands))
        count, Z = defaultdict(int), []
        for i in rng.permutation(len(cands)):
            c = cands[i]
            if count[c["family"]] < LAB["per_family"] and n[i] >= 3 and novel(Zc[i], Z):
                Z.append(Zc[i])
                count[c["family"]] += 1
                cat.append({**c, "sid": len(cat), "category": CATEGORY[c["family"]], "born": born, "retired": None, "origin": "genesis", "parent": -1})
    return cat


def propose(cat, winners, hints, rng):
    if winners and rng.random() < 0.5:
        parent = cat[int(rng.choice(winners))]
        s = {"family": parent["family"], "market": parent["market"], "params": dict(parent["params"]), "origin": "mutation", "parent": parent["sid"]}
        move = rng.choice(["param", "filter", "market"])
        fam_hints = [c for c in hints if c["family"] == s["family"]]
        if move == "filter" and fam_hints:
            c = fam_hints[int(rng.integers(len(fam_hints)))]
            s["params"]["filter"] = [c["dim"], c["bucket"]]
        elif move == "market":
            s["market"] = str(rng.choice([m for m in MARKETS if m != s["market"]]))
        else:
            space = SPACE[s["family"]]
            k = str(rng.choice([k for k, v in space.items() if len(v) > 1]))
            s["params"][k] = space[k][int(rng.integers(len(space[k])))]
        return s
    fam = str(rng.choice(list(SPACE)))
    return {"family": fam, "market": str(rng.choice(list(MARKETS))), "origin": "fresh", "parent": -1,
            "params": {k: v[int(rng.integers(len(v)))] for k, v in SPACE[fam].items()}}


def evolve(cat, board, cells, fr, trades, today, rng, target, p0):
    b = board[board["retired"].isna()]
    proven = b[(b["fwd_days"] >= LAB["prove_days"]) & (b["fwd_n"] >= LAB["prove_trades"])]
    limit = max(1, int(LAB["max_turnover"] * len(b)))
    broke = b[money.hopeless(b, p0)].sort_values("usd_resolved", ascending=False)["sid"].tolist()
    out = broke[:limit]
    out += [s for s in proven[proven["fwd_t"] < LAB["retire_t"]].nsmallest(limit, "fwd_t")["sid"].tolist() if s not in out][:limit - len(out)]
    out += [s for s in b[(b["fwd_days"] >= LAB["idle_days"]) & (b["fwd_n"] == 0)]["sid"].tolist() if s not in out][:limit - len(out)]
    out += [sid for sid in b[b["knocked_out"]]["sid"].tolist() if sid not in out]
    earners = b[b["usd_ranked"].astype(bool) & (b["usd_passed"].fillna(0) > 0)].sort_values(["usd_ev", "usd_p_pass"], ascending=False, na_position="last")
    winners = earners.head(max(1, len(earners) // 4))["sid"].tolist()
    winners += [s for s in b[b["usd_paid"].fillna(0) > 0]["sid"].tolist() if s not in winners]
    if not winners:
        winners = proven[proven["fwd_t"] > 1.0].nlargest(max(1, len(proven) // 4), "fwd_t")["sid"].tolist()
    hints = [c for c in cells if c["dim"] in DAY_DIMS and c["days"] >= 10 and c["t"] > 1.5]
    for sid in out:
        cat[sid]["retired"] = today
    keys, born, rows = {key(s) for s in cat}, [], []
    peers = defaultdict(list)
    for s in cat:
        if s["retired"] is None:
            peers[s["market"]].append(s["sid"])
    for _ in range(target - len(b) + len(out)):
        for _ in range(60):
            s = propose(cat, winners, hints, rng)
            if key(s) in keys:
                continue
            s.update(sid=len(cat), category=CATEGORY[s["family"]], born=today, retired=None)
            market = s["market"]
            days = [r[0] for r in fr[market][-120:]]
            tr = [t for day, a, ctx, regime, _ in fr[market] for t in day_trades([s], market, day, a, ctx, regime)]
            old = trades[trades["sid"].isin(peers[market]) & trades["day"].isin(days)]
            Z = zscores(list(old[COLS[:9]].itertuples(index=False, name=None)) + rows, peers[market], days)
            if len(tr) < 3 or not novel(zscores(tr, [s["sid"]], days)[0], Z[~np.isnan(Z).any(axis=1)]):
                continue
            cat.append(s)
            keys.add(key(s))
            peers[market].append(s["sid"])
            born.append(s["sid"])
            rows += tr
            break
    return out, born, rows


def save_catalog(cat):
    pd.DataFrame([{**s, "params": json.dumps(s["params"])} for s in cat]).to_parquet(DB / "strategies.parquet", index=False)


def load_catalog():
    f = DB / "strategies.parquet"
    if not f.exists():
        return []
    return [{**r, "params": json.loads(r["params"]), "retired": r["retired"] if isinstance(r["retired"], str) else None}
            for r in pd.read_parquet(f).to_dict("records")]


def store_trades(rows):
    for d, part in pd.DataFrame(rows, columns=COLS).groupby("day"):
        f = DB / "trades" / f"{d}.parquet"
        if f.exists():
            part = pd.concat([pd.read_parquet(f), part]).drop_duplicates(["sid", "day", "t_in"])
        part.to_parquet(f, index=False)


def analyse(trades, cat, ctx, live_start):
    accounts, payouts, trail = shadow.run(trades, cat, live_start)
    backtest, _, _ = shadow.run(trades, cat, live_start, backtest=True)
    sl = money.slots(accounts)
    board = analysis.leaderboard(trades, cat, ctx, accounts, backtest, live_start, sl)
    t = analysis.with_regimes(trades, cat, ctx, live_start)
    return accounts, payouts, backtest, board, t, analysis.regimes(t), sl, trail


def main():
    now = datetime.now(timezone.utc)
    today = trading_day(now).isoformat()
    (DB / "trades").mkdir(parents=True, exist_ok=True)
    state_f = DB / "state.json"
    state = json.loads(state_f.read_text()) if state_f.exists() else {"live_start": today}
    if state.get("schema") != LAB["schema"]:
        for f in (DB / "trades").glob("*.parquet"):
            f.unlink()
        state = {"schema": LAB["schema"], "live_start": state["live_start"], "done": {}, "week": None, "evolution": []}
    fr, current = frames({m: data.load(m) for m in MARKETS}, data.load_vix(), now)
    cat = load_catalog()
    if not cat:
        cat = genesis(fr, state["live_start"], np.random.default_rng(LAB["schema"]))
        save_catalog(cat)
    state.setdefault("target", len(cat))
    by_market = defaultdict(list)
    for s in cat:
        by_market[s["market"]].append(s)
    rows = []
    for market, frs in fr.items():
        for day, a, ctx, regime, _ in frs:
            if day > state["done"].get(market, ""):
                rows += day_trades([s for s in by_market[market] if s["retired"] is None or day <= s["retired"]], market, day, a, ctx, regime)
                state["done"][market] = day
    store_trades(rows)
    week = "{}-W{:02d}".format(*tuple(trading_day(now).isocalendar())[:2])
    code = hashlib.md5(b"".join(f.read_bytes() for f in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()
    unchanged = not rows and week == state["week"] and code == state.get("code") and (DB / "summary.json").exists()
    state["code"] = code
    if unchanged:
        state_f.write_text(json.dumps(state))
        print("lab ok: no new sessions")
        return
    ctx_df = pd.DataFrame([r[4] for frs in fr.values() for r in frs])
    ctx_df.to_parquet(DB / "context.parquet", index=False)
    trades = pd.read_parquet(DB / "trades")
    accounts, payouts, backtest, board, t, cells, sl, trail = analyse(trades, cat, ctx_df, state["live_start"])
    retired, born, new = [], [], []
    if week != state["week"]:
        if state["week"] is not None:
            retired, born, new = evolve(cat, board, cells, fr, trades, today, np.random.default_rng(int(today.replace("-", ""))), state["target"],
                                        money.pooled_pass(sl))
            state["evolution"] = (state["evolution"] + [{"week": week, "retired": len(retired), "born": len(born)}])[-52:]
            store_trades(new)
            save_catalog(cat)
        state["week"] = week
        state_f.write_text(json.dumps(state))
        if new:
            trades = pd.read_parquet(DB / "trades")
        if retired or born:
            accounts, payouts, backtest, board, t, cells, sl, trail = analyse(trades, cat, ctx_df, state["live_start"])
    live_trades = trades[trades["day"] >= trades["sid"].map({s["sid"]: max(state["live_start"], s["born"]) for s in cat})]
    playbook.update_picks(state, board, sl, live_trades["day"].max() if len(live_trades) else state["live_start"], week)
    days = sorted(d for d in ctx_df["day"].unique() if d >= state["live_start"])
    books = playbook.run(live_trades, cat, state, days)
    accounts.to_parquet(DB / "accounts.parquet", index=False)
    backtest.to_parquet(DB / "accounts_backtest.parquet", index=False)
    payouts.to_parquet(DB / "payouts.parquet", index=False)
    trail.to_parquet(DB / "funded_days.parquet", index=False)
    board.to_parquet(DB / "leaderboard.parquet", index=False)
    pd.DataFrame(cells).to_parquet(DB / "regimes.parquet", index=False)
    state_f.write_text(json.dumps(state))
    summary = analysis.summarize(board, t, cells, accounts, backtest, payouts, current, state, now, ERRORS, sl, books)
    summary["learning"] = analysis.clean(playbook.compare(books))
    summary["funded_trail"] = analysis.clean(analysis.funded_trail(trail))
    summary["funded_top"] = analysis.clean(analysis.funded_top(accounts, payouts, trail, cat))
    (DB / "summary.json").write_text(json.dumps(summary, separators=(",", ":")))
    print(f"lab ok: {len(board)} strategies, {len(rows)} new trades, {len(trades)} total, {len(accounts)} accounts, errors={ERRORS}")


if __name__ == "__main__":
    main()
