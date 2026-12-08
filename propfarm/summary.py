from collections import defaultdict
from datetime import date

from .config import BANKROLL, FIRMS, STRATEGIES, STREAMS

FIRM_NAMES = {"topstep": "Topstep", "apex": "Apex"}
MARKET_NAMES = {"MES": "S&P 500", "MNQ": "Nasdaq", "MCL": "olie", "MGC": "goud", "ZN": "10-jaars rente"}
KIND_NAMES = {"noise_area": "Noise-area momentum", "close_momentum": "Slot-momentum"}


def _fmt_r(x):
    return f"{x:+.2f}R".replace(".", ",")


def build(p, bars, errors, generated, mode):
    live_start = p.live_start or ""
    streams = []
    active_by_stream = defaultdict(int)
    for a in p.accounts:
        if a.status in ("active", "pending"):
            active_by_stream[a.stream] += 1
    for s in STREAMS:
        post = p.learner.posterior(s)
        tr = p.learner.trades[s]
        live = [t for t in tr if t["ts"] >= live_start]
        kind, market = s.split(":")
        streams.append({
            "stream": s, "strategy": STRATEGIES[kind]["name"], "kind": kind, "market": market,
            "n": post["n"], "n_live": len(live), "mean": round(post["mean"], 4), "raw_mean": round(post["raw_mean"], 4),
            "live_mean": round(sum(t["r"] for t in live) / len(live), 4) if live else None,
            "p_edge": round(post["p_edge"], 3), "tpd": round(post["trades_per_day"], 2), "retired": post["retired"],
            "accounts": active_by_stream[s], "win_rate": round(sum(t["r"] > 0 for t in tr) / len(tr), 3) if tr else None,
            "curve": _curve([t["r"] for t in tr]),
        })
    streams.sort(key=lambda x: -x["p_edge"])

    firms = {}
    for f in FIRMS:
        acc = [a for a in p.accounts if a.firm == f]
        ev = [e for e in p.events if e.get("firm") == f]
        firms[f] = {
            "name": FIRM_NAMES[f],
            "eval": sum(a.phase == "eval" and a.status == "active" for a in acc),
            "funded": sum(a.phase == "funded" and a.status == "active" for a in acc),
            "pending": sum(a.status == "pending" for a in acc),
            "failed_eval": sum(a.phase == "eval" and a.status == "failed" for a in acc),
            "failed_funded": sum(a.phase == "funded" and a.status == "failed" for a in acc),
            "expired": sum(a.status == "expired" for a in acc),
            "graduated": sum(a.status == "graduated" for a in acc),
            "bought": len(acc),
            "passed": sum(a.phase == "funded" or a.status == "pending" for a in acc),
            "payouts": sum(e["type"] == "payout" for e in ev),
            "payouts_net": round(sum(e.get("net", 0) for e in ev if e["type"] == "payout"), 2),
            "fees": round(sum(e.get("amount", 0) for e in ev if e["type"] == "fee"), 2),
            "pass_rate": round(p.pass_rate(f), 3), "trade_costs": round(sum(a.trade_costs for a in acc), 2),
            "max_funded": FIRMS[f]["max_funded"],
        }

    weekly = defaultdict(lambda: {"fees": 0.0, "payouts": 0.0})
    for e in p.events:
        d = date.fromisoformat(e["day"])
        wk = f"{d.isocalendar().year}-W{d.isocalendar().week:02d}"
        if e["type"] == "fee":
            weekly[wk]["fees"] += e["amount"]
        elif e["type"] == "payout":
            weekly[wk]["payouts"] += e["net"]
    weekly = [{"week": k, "fees": round(v["fees"], 2), "payouts": round(v["payouts"], 2),
               "net": round(v["payouts"] - v["fees"], 2)} for k, v in sorted(weekly.items())]

    order = {"active": 0, "pending": 1, "graduated": 2, "failed": 3, "expired": 4}
    accounts = []
    for a in sorted(p.accounts, key=lambda a: (order[a.status], a.firm, a.id)):
        kind, market = a.stream.split(":")
        f = FIRMS[a.firm]
        accounts.append({
            "id": a.id, "firm": a.firm, "phase": a.phase, "status": a.status, "market": market,
            "strategy": STRATEGIES[kind]["name"], "kind": kind, "balance": round(a.B, 2), "floor": round(a.floor(), 2),
            "target": f["target"] if a.phase == "eval" else None, "win_days": a.win_days, "need_days": f["win_days"],
            "payouts": len(a.payouts), "paid": round(sum(x[2] for x in a.payouts), 2), "cost": round(a.cost, 2), "trade_costs": round(a.trade_costs, 2),
            "opened": a.opened, "funded_on": a.funded_on, "closed_on": a.closed_on, "reason": a.reason,
            "trades": a.trades, "days": a.days_traded, "risk": a.risk, "in_trade": bool(a.pos), "dir": a.pos["dir"] if a.pos else 0,
            "history": a.history[-40:],
        })

    insights = _insights(streams, firms, p)
    return {
        "generated": generated, "mode": mode, "live_start": live_start, "current_day": p.current_day.isoformat() if p.current_day else None,
        "bankroll": {"start": BANKROLL["start_cash"], "cash": round(p.cash, 2), "fees": round(p.totals["fees"], 2),
                     "payouts": round(p.totals["payouts"], 2), "net": round(p.cash - BANKROLL["start_cash"], 2),
                     "budget_left": round(p.budget, 2)},
        "daily": p.daily[-120:], "weekly": weekly[-26:], "firms": firms, "accounts": accounts, "streams": streams,
        "sizing": p.sizing, "insights": insights,
        "events": [e for e in p.events if e["type"] != "fee"][-60:][::-1],
        "data": {m: {"last_bar": df.index[-1].isoformat() if len(df) else None, "bars": len(df)} for m, df in bars.items() if m in MARKET_NAMES},
        "errors": errors,
        "sources": {k: v["source"] for k, v in STRATEGIES.items()},
    }


def _usd(x):
    return f"{x:,.0f}".replace(",", ".")


def _curve(rs, points=40):
    if not rs:
        return []
    cum, out = 0.0, []
    for r in rs:
        cum += r
        out.append(round(cum, 2))
    step = max(1, len(out) // points)
    return out[::step] + ([out[-1]] if (len(out) - 1) % step else [])


def _insights(streams, firms, p):
    out = []
    ranked = [s for s in streams if s["n"] >= 10]
    if ranked:
        b = ranked[0]
        out.append(f"Sterkste stroom: {KIND_NAMES[b['kind']]} op {MARKET_NAMES[b['market']]}, {_fmt_r(b['raw_mean'])} per trade over {b['n']} trades. "
                   f"Kans op een echte edge {round(b['p_edge'] * 100)}%. Krijgt voorrang bij nieuwe accounts.")
        w = ranked[-1]
        if w is not b:
            out.append(f"Zwakste stroom: {KIND_NAMES[w['kind']]} op {MARKET_NAMES[w['market']]}, {_fmt_r(w['raw_mean'])} per trade over {w['n']} trades.")
    retired = [s for s in streams if s["retired"]]
    if retired:
        names = ", ".join(f"{KIND_NAMES[s['kind']].lower()} op {MARKET_NAMES[s['market']]}" for s in retired)
        out.append(f"Uitgeschakeld voor nieuwe accounts: {names}. Ze worden in de schaduw gevolgd en komen terug als het bewijs draait.")
    for f, d in firms.items():
        if d["bought"]:
            out.append(f"{d['name']}: {d['passed']} van {d['bought']} evaluaties gehaald, geschatte slagingskans {round(d['pass_rate'] * 100)}%. "
                       f"Uitbetaald: ${_usd(d['payouts_net'])}, kosten: ${_usd(d['fees'])}.")
    reasons = defaultdict(int)
    for a in p.accounts:
        if a.status == "failed":
            reasons[f"{a.phase}"] += 1
    if reasons:
        out.append(f"Opgeblazen: {reasons.get('eval', 0)} in evaluatie, {reasons.get('funded', 0)} funded.")
    for key, s in list(p.sizing.items())[:4]:
        firm, stream = key.split("|")
        out.append(f"Sizing {FIRM_NAMES[firm]} op {MARKET_NAMES[stream.split(':')[1]]}: ${s['eval']:.0f} risico per trade in evaluatie, "
                   f"${s['funded']:.0f} funded. Modelwaarde per aankoop ${s['ev']:.0f}, slagingskans {round(s['pass'] * 100)}%.")
    return out
