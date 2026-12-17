import json
import math

import numpy as np
import pandas as pd

from . import money
from .config import FIRMS, LAB, MARKETS, REGIMES

DIMS = ["trend", "vol", "volume", "gap", "vix", "sentiment", "dow", "phase", "tod", "rvol"]
LMH = ["low", "normal", "high"]


def fdr(p, eligible, total):
    order = np.argsort(np.where(eligible, p, np.inf))
    passed, cut = np.zeros(len(p), bool), 0
    for k, i in enumerate(order[:int(eligible.sum())], 1):
        if p[i] <= LAB["fdr_q"] * k / total:
            cut = k
    passed[order[:cut]] = True
    return passed


def p_positive(t):
    return 0.5 * math.erfc(t / math.sqrt(2)) if t == t else 1.0


def catalog_frame(cat, live_start):
    meta = pd.DataFrame([{**{k: s[k] for k in ("sid", "family", "category", "market", "born", "retired", "origin", "parent")},
                          "params": json.dumps(s["params"])} for s in cat])
    meta["start"] = meta["born"].where(meta["born"] > live_start, live_start)
    return meta


def window(agg, flag, sids, days, prefix, full):
    x = agg.xs(flag, level="fwd").reindex(sids).fillna(0) if flag in agg.index.get_level_values("fwd") else pd.DataFrame(0.0, index=sids, columns=agg.columns)
    x = {c: x[c].to_numpy(float) for c in x.columns}
    N = np.asarray(days, float)
    mean_d = np.divide(x["s1"], N, out=np.zeros(len(N)), where=N > 0)
    var = np.divide(x["s2"] - N * mean_d ** 2, N - 1, out=np.zeros(len(N)), where=N > 1)
    sd = np.sqrt(np.maximum(var, 0))
    ok = (sd > 0) & (N > 1)
    out = {"days": N.astype(int), "n": x["n"].astype(int), "mean": x["mean"], "total": x["total"], "win": x["win"],
           "sharpe": np.where(ok, mean_d / np.where(ok, sd, 1) * math.sqrt(252), 0.0),
           "t": np.where(ok, mean_d / np.where(ok, sd, 1) * np.sqrt(N), 0.0), "dd": x["dd"],
           "ratio": np.divide(x["total"], -x["dd"], out=np.zeros(len(N)), where=x["dd"] < 0),
           "score": x["total"] / (np.maximum(x["sd"], 1.0) * np.sqrt(x["n"] + 20))}
    if full:
        out.update(freq=np.divide(x["n"], N, out=np.zeros(len(N)), where=N > 0), gross=x["gross"], cost=x["cost"],
                   pf=np.divide(x["gain"], x["loss"], out=np.zeros(len(N)), where=x["loss"] > 0), best_day=x["best"], worst_day=x["worst"],
                   mae=x["mae"], mfe=x["mfe"], hold_min=x["hold"], long_share=x["long"])
    return pd.DataFrame({f"{prefix}_{k}": np.asarray(v) for k, v in out.items()}, index=sids)


BT_PROP = ["attempts", "passed", "blown", "payouts", "paid", "fees", "net"]


def flags(accounts):
    return accounts.assign(passed=accounts["passed_on"].notna(), funded_now=(accounts["phase"] == "funded") & (accounts["status"] == "active"),
                           blown=accounts["status"] == "failed", active=accounts["status"].isin(["active", "pending"]))


def prop_stats(accounts):
    prop = flags(accounts).groupby("sid").agg(
        attempts=("attempt", "size"), passed=("passed", "sum"), funded_now=("funded_now", "sum"), blown=("blown", "sum"),
        accounts_active=("active", "sum"), payouts=("payouts", "sum"), paid=("paid", "sum"), fees=("fees", "sum"),
        trade_costs=("trade_costs", "sum"), pnl_total=("pnl", "sum"), days_to_pass=("days_to_pass", "mean"),
        funded_days=("funded_days", "mean"), stake=("stake", "sum"), acc_trades=("trades", "sum"))
    prop["net"] = prop["paid"] - prop["fees"]
    prop["stake_trade"] = prop["stake"] / prop["acc_trades"].clip(lower=1)
    prop["pnl_trade"] = prop["pnl_total"] / prop["acc_trades"].clip(lower=1)
    return prop.drop(columns=["stake", "acc_trades"])


def verdict(accounts, days):
    a = flags(accounts)
    net = a.groupby("sid").agg(paid=("paid", "sum"), fees=("fees", "sum"), pnl=("pnl", "sum"), passed=("passed", "sum"))
    return {"days": days, "attempts": len(a), "passed": int(a["passed"].sum()), "funded_now": int(a["funded_now"].sum()),
            "blown": int(a["blown"].sum()), "payouts": int(a["payouts"].sum()), "paid": a["paid"].sum(), "fees": a["fees"].sum(),
            "strategies": len(net), "with_pass": int((net["passed"] > 0).sum()), "with_payout": int((net["paid"] > 0).sum()),
            "net_positive": int((net["paid"] > net["fees"]).sum()), "trading_positive": int((net["pnl"] > 0).sum())}


def leaderboard(trades, cat, ctx, accounts, backtest, live_start, sl):
    meta = catalog_frame(cat, live_start)
    days = {m: np.sort(g["day"].to_numpy()) for m, g in ctx.groupby("market")}
    n_bt, n_fwd = [], []
    for m, start, retired in zip(meta["market"], meta["start"], meta["retired"]):
        d = days.get(m, np.array([]))
        i = int(np.searchsorted(d, start))
        j = int(np.searchsorted(d, retired, side="right")) if isinstance(retired, str) else len(d)
        n_bt.append(i)
        n_fwd.append(max(j - i, 0))
    t = trades.merge(meta[["sid", "start"]], on="sid")
    t = t.assign(fwd=t["day"] >= t["start"], win=t["r"] > 0, gross=t["r"] + t["cost_r"], hold=(t["t_out"] - t["t_in"]) * 5,
                 long=t["dir"] > 0, gain=t["r"].clip(lower=0), loss=(-t["r"]).clip(lower=0))
    agg = t.groupby(["sid", "fwd"]).agg(n=("r", "size"), mean=("r", "mean"), total=("r", "sum"), win=("win", "mean"), gross=("gross", "mean"),
                                        cost=("cost_r", "mean"), mae=("mae_r", "mean"), mfe=("mfe_r", "mean"), hold=("hold", "mean"),
                                        long=("long", "mean"), gain=("gain", "sum"), loss=("loss", "sum"), sd=("r", "std"))
    d = t.groupby(["sid", "fwd", "day"], as_index=False)["r"].sum().sort_values(["sid", "fwd", "day"])
    d["cum"] = d.groupby(["sid", "fwd"])["r"].cumsum()
    d["dd"] = d["cum"] - d.groupby(["sid", "fwd"])["cum"].cummax().clip(lower=0)
    d["sq"] = d["r"] ** 2
    agg = agg.join(d.groupby(["sid", "fwd"]).agg(s1=("r", "sum"), s2=("sq", "sum"), dd=("dd", "min"), best=("r", "max"), worst=("r", "min")))
    sids = meta["sid"].to_numpy()
    board = meta.set_index("sid").join(window(agg, True, sids, n_fwd, "fwd", True)).join(window(agg, False, sids, n_bt, "bt", False))
    board = board.join(prop_stats(accounts).add_prefix("prop_")).join(prop_stats(backtest)[BT_PROP].add_prefix("btprop_"))
    board = board.join(money.per_strategy(sl, sids))
    board = board.reset_index()
    active = board["retired"].isna().to_numpy()
    board["fwd_p"] = [p_positive(x) for x in board["fwd_t"]]
    proven = active & (board["fwd_days"] >= LAB["prove_days"]).to_numpy() & (board["fwd_n"] >= LAB["prove_trades"]).to_numpy()
    board["promoted"] = fdr(board["fwd_p"].to_numpy(), proven, int(active.sum())) & (board["fwd_mean"] > 0).to_numpy() & (board["bt_mean"] > 0).to_numpy()
    board["phase"] = np.where(board["fwd_n"] > 0, "live", "backtest")
    board["score"] = np.where(board["phase"] == "live", board["fwd_score"], board["bt_score"])
    combos = len(FIRMS) * len(LAB["profiles"])
    blown = flags(accounts).groupby(["sid", "firm", "profile"])["blown"].any().groupby("sid").sum().reindex(board["sid"]).fillna(0).to_numpy()
    board["knocked_out"] = (blown == combos) & (board["prop_passed"].fillna(0) == 0).to_numpy()
    board["early"] = money.early(board)
    order = board[active & ~board["knocked_out"].to_numpy()].sort_values(
        ["usd_ranked", "usd_ev", "early", "phase", "score"], ascending=[False, False, False, False, False], na_position="last").index
    board["rank"] = pd.Series(np.arange(1, len(order) + 1), index=order)
    return board


def with_regimes(trades, cat, ctx, live_start):
    meta = catalog_frame(cat, live_start)[["sid", "family", "category", "market", "start"]]
    t = trades.merge(meta, on="sid").merge(ctx[["market", "day"] + [c for c in ctx.columns if c.startswith("b_")]], on=["market", "day"], how="left")
    slots = t["market"].map({m: (int(s["close"][:2]) * 60 + int(s["close"][3:]) - int(s["open"][:2]) * 60 - int(s["open"][3:])) // 5 for m, s in MARKETS.items()})
    cut = lambda x, lo, hi, labels: pd.cut(x, [-np.inf, lo, hi, np.inf], labels=labels).astype(object)
    t["b_tod"] = cut(t["t_in"] / slots, *REGIMES["tod"], ["open", "midday", "close"])
    t["b_rvol"] = cut(t["rvol"], *REGIMES["ratio"], LMH)
    t["fwd"] = t["day"] >= t["start"]
    return t


def regimes(t):
    cells = []
    for dim in DIMS:
        col = f"b_{dim}"
        daily = t[t[col].notna()].groupby(["family", col, "day", "fwd"])["r"].agg(["mean", "count"]).reset_index()
        for (fam, b), x in daily.groupby(["family", col]):
            by_day = x.groupby("day")["mean"].mean()
            fwd = x[x["fwd"]]["mean"]
            sd, sd_f = by_day.std() if len(by_day) > 1 else 0.0, fwd.std() if len(fwd) > 1 else 0.0
            cells.append({
                "family": fam, "dim": dim, "bucket": str(b), "days": len(by_day), "trades": int(x["count"].sum()),
                "mean": round(float(by_day.mean()), 4), "t": round(float(by_day.mean() / (sd / math.sqrt(len(by_day)))), 2) if sd else 0.0,
                "days_fwd": len(fwd), "mean_fwd": round(float(fwd.mean()), 4) if len(fwd) else 0.0,
                "p": p_positive(float(fwd.mean() / (sd_f / math.sqrt(len(fwd))))) if sd_f else 1.0,
            })
    p = np.array([c["p"] for c in cells])
    ok = np.array([c["days_fwd"] >= REGIMES["min_days"] for c in cells])
    for c, passed in zip(cells, fdr(p, ok, len(cells)) if len(cells) else []):
        c["confirmed"] = bool(passed and c["mean_fwd"] > 0 and c["mean"] > 0)
    return cells


def funded_trail(trail):
    if trail.empty:
        return []
    g = trail.groupby("day")
    out = pd.DataFrame({"n": g.size(), "plus": g["balance"].apply(lambda x: int((x > 0).sum())), "balance": g["balance"].sum(),
                        "day_pnl": g["day_pnl"].sum(), "w1": g["win_days"].apply(lambda x: int((x >= 1).sum())),
                        "w3": g["win_days"].apply(lambda x: int((x >= 3).sum())), "w5": g["win_days"].apply(lambda x: int((x >= 5).sum())),
                        "paid_out": g["payouts"].apply(lambda x: int((x > 0).sum()))})
    return out.reset_index().to_dict("records")


def funded_top(accounts, payouts, trail, cat, n=10):
    """Best running funded shadow accounts: profit = balance + gross payouts, days with a positive day."""
    k = ["sid", "firm", "profile", "attempt"]
    f = accounts[(accounts["phase"] == "funded") & (accounts["status"] == "active")]
    if f.empty or trail.empty:
        return []
    t = trail.merge(f[k], on=k).sort_values("day")
    days = t.groupby(k, as_index=False).agg(day=("day", "last"), days=("day", "size"),
                                            plus_days=("day_pnl", lambda x: int((x > 0).sum())))
    gross = payouts.groupby(k, as_index=False)["gross"].sum()
    out = days.merge(f[k + ["funded_on", "balance", "payouts", "paid"]], on=k).merge(gross, on=k, how="left")
    out["profit"] = out["balance"] + out["gross"].fillna(0.0)
    out = out.sort_values(["profit", "plus_days"], ascending=False).head(n)
    names = {s["sid"]: s for s in cat}
    return [{"sid": int(r["sid"]), "family": names[r["sid"]]["family"], "market": names[r["sid"]]["market"], "firm": r["firm"],
             "profile": r["profile"], "attempt": int(r["attempt"]), "funded_on": r["funded_on"], "day": r["day"],
             "days": int(r["days"]), "plus_days": int(r["plus_days"]), "profit": round(float(r["profit"]), 2),
             "balance": round(float(r["balance"]), 2), "payouts": int(r["payouts"]), "paid": round(float(r["paid"]), 2)}
            for r in out.to_dict("records")]


def clean(x):
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if x != x or abs(x) == math.inf else round(float(x), 4)
    if isinstance(x, (np.integer, np.bool_)):
        return x.item()
    return x


def summarize(board, t, cells, accounts, backtest, payouts, current, state, now, errors, sl, books):
    active = board[board["retired"].isna()]
    live = bool((active["phase"] == "live").any())
    cats = {}
    for c, g in t.groupby("category"):
        b = active[active["category"] == c]
        edge = np.where(b["fwd_n"] > 0, b["fwd_mean"], b["bt_mean"])
        cats[c] = {"strategies": len(b), "families": int(b["family"].nunique()), "trades": len(g), "mean": g["r"].mean(),
                   "gross": (g["r"] + g["cost_r"]).mean(), "cost": g["cost_r"].mean(), "positive": int((edge > 0).sum())}
    keep = ["sid", "rank", "family", "category", "market", "origin", "promoted", "early"]
    stat = ["n", "days", "mean", "total", "win", "sharpe", "dd", "ratio"]
    a = active[~active["knocked_out"]]
    a = a.fillna({c: 0 for c in a.columns if "prop_" in c})
    dser = t[t["fwd"]].groupby(["sid", "day"])["r"].agg(s="sum", n="size").reset_index().sort_values("day")
    daily = {sid: [[d, round(float(sm), 3), int(nn)] for d, sm, nn in g[["day", "s", "n"]].values][-40:]
             for sid, g in dser.groupby("sid")}

    def top(by, need=None):
        rows = []
        for r in (a[a[need] > 0] if need else a).sort_values(by, ascending=[x == "rank" for x in by]).head(12).to_dict("records"):
            rows.append({**{k: r[k] for k in keep}, "params": json.loads(r["params"]),
                         "live": {k: r[f"fwd_{k}"] for k in stat + ["freq", "pf"]}, "backtest": {k: r[f"bt_{k}"] for k in stat},
                         "prop": {k[5:]: v for k, v in r.items() if k.startswith("prop_")},
                         "btprop": {k[7:]: v for k, v in r.items() if k.startswith("btprop_")},
                         "usd": {k[4:]: v for k, v in r.items() if k.startswith("usd_")},
                         "daily": daily.get(r["sid"], [])})
        return rows
    leaders = top(["rank"])
    funded = top(["prop_passed", "prop_pnl_total"], "prop_passed")
    paid = top(["prop_paid", "prop_net"], "prop_paid")
    days_live = int(t[t["fwd"]]["day"].nunique())
    days_bt = int(t[~t["fwd"]]["day"].nunique())
    econ = {}
    if len(accounts):
        for (firm, profile), g in flags(accounts).groupby(["firm", "profile"]):
            econ.setdefault(firm, {})[profile] = {
                "attempts": len(g), "active": int(g["active"].sum()), "passed": int(g["passed"].sum()), "funded_now": int(g["funded_now"].sum()),
                "blown": int(g["blown"].sum()), "payouts": int(g["payouts"].sum()), "paid": g["paid"].sum(), "fees": g["fees"].sum(),
                "trade_costs": g["trade_costs"].sum(), "days_to_pass": g["days_to_pass"].mean(), "funded_days": g["funded_days"].mean(),
                "risk": LAB["profiles"][profile]}
    mes = current.get("MES", {})
    best = sorted((c for c in cells if c["days"] >= 8 and c["mean"] > 0), key=lambda c: -c["t"])[:8]
    return clean({
        "generated": now.isoformat(), "live_start": state["live_start"], "phase": "live" if live else "backtest",
        "strategies": len(active), "retired": int(board["retired"].notna().sum()), "knocked_out": int(active["knocked_out"].sum()), "families": int(active["family"].nunique()),
        "markets": sorted(MARKETS), "firms": list(FIRMS), "profiles": LAB["profiles"],
        "accounts": int(accounts["status"].isin(["active", "pending"]).sum()) if len(accounts) else 0,
        "accounts_total": len(accounts), "payouts": len(payouts), "paid": payouts["net"].sum() if len(payouts) else 0,
        "trades_total": len(t), "trades_fwd": int(t["fwd"].sum()), "cost_mean": t["cost_r"].mean(), "gross_mean": (t["r"] + t["cost_r"]).mean(),
        "categories": cats, "leaders": leaders, "top_funded": funded, "top_paid": paid,
        "verdict": {"live": verdict(accounts, days_live), "backtest": verdict(backtest, days_bt)}, "promoted": int(active["promoted"].sum()), "economics": econ,
        "evolution": state["evolution"][-8:],
        "rules": {k: LAB[k] for k in ("prove_days", "prove_trades", "retire_t", "max_turnover", "max_corr", "min_resolved", "usd_retire_resolved")},
        "money": money.summary_rows(sl), "pooled_pass": money.pooled_pass(sl), "ranked": int(active["usd_ranked"].astype(bool).sum()),
        "playbooks": books,
        "picture": {"markets": {m: {k: c[k] for k in ("trend", "vol", "volume")} | {"ret5": c["ret5"]} for m, c in current.items()},
                    "vix": mes.get("vix_level"), "vix_trend": mes.get("vix"), "sentiment": mes.get("sentiment")},
        "regimes": {"cells": len(cells), "confirmed": [c for c in cells if c["confirmed"]], "best": best},
        "errors": errors,
    })
