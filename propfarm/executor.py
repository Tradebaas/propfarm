import json
import os
import subprocess
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import lab
from .config import COMMISSION, EXECUTOR, FIRMS, MARKETS, SLIPPAGE_TICKS
from .families import INF, Frame, signals
from .topstepx import LONG, WORKING, Client, TopstepXError, parse, roundtrips

ET = ZoneInfo("America/New_York")
HOME = Path(os.environ.get("PROPFARM_HOME", Path.home() / ".propfarm"))
OUT = HOME / "exec"
STATE = HOME / "state.json"
STOP = HOME / "STOP"


def log(msg):
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def window(market, day):
    spec = MARKETS[market]
    at = lambda hhmm: datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time(), ET)
    return at(spec["open"]), at(spec["close"])


def slots(market, day):
    start, end = window(market, day)
    return int((end - start).total_seconds() // 300)


def pad(a, n):
    """Fill gaps and the rest of the session with the last close, so the lab's code sees a full day."""
    out = np.full((n, 5), np.nan)
    out[:len(a)] = a
    filled = np.flatnonzero(~np.isnan(out[:, 3]))
    for t in range(n):
        if np.isnan(out[t, 3]):
            p = out[t - 1, 3] if t else out[filled[0], 0]
            out[t] = (p, p, p, p, 0.0)
    return out


def frame(bars, market, day, now):
    """Today's closed 5-minute bars in their session slots; returns the padded day and the last closed slot."""
    start, _ = window(market, day)
    n = slots(market, day)
    a = np.full((n, 5), np.nan)
    for b in bars:
        ts = parse(b["t"])
        slot = int((ts - start).total_seconds() // 300)
        if 0 <= slot < n and ts + timedelta(minutes=5) <= now:
            a[slot] = (b["o"], b["h"], b["l"], b["c"], b["v"] or 0)
    filled = np.flatnonzero(~np.isnan(a[:, 3]))
    if not len(filled):
        return None, -1
    last = int(filled[-1])
    return pad(a[:last + 1], n), last


def history(client, contract, market, day):
    start, _ = window(market, day)
    bars = client.bars(contract["id"], start - timedelta(days=45), start)
    df = pd.DataFrame(bars)
    if df.empty:
        return []
    df = df.rename(columns={"t": "ts"}).set_index(pd.to_datetime(df["t"], utc=True))[["o", "h", "l", "c", "v"]]
    sess = lab.sessions(df, market)
    return [sess[d] for d in sorted(sess) if d < day]


def evaluate(strategy, a, hist, day, tick):
    ctx = lab.context(hist)
    if ctx is None:
        return None
    ctx["ante"]["spx_trend"] = None
    ctx["vix_ratio"] = None
    gap = (a[0, 0] / ctx["pc"] - 1) / ctx["sig"]
    regime = {**lab.buckets(ctx["ante"], None, gap), **lab.calendar(day)}
    return signals(strategy["family"], strategy["params"], Frame(a, ctx, regime, tick))


def size(market, dist, contract):
    tick, pv = contract["tickSize"], contract["tickValue"] / contract["tickSize"]
    cost = 2 * SLIPPAGE_TICKS * tick * pv + COMMISSION["topstep"][market]
    cap = EXECUTOR["rules"]["max_minis"] * MARKETS[market].get("ratio", 10)
    return min(int(EXECUTOR["risk"] // (dist * pv + cost)), cap)


def day_loss(client, account, start):
    """Realized P&L today, from the account's fills since the session open."""
    fills = client.trades(account, start)
    return sum((t.get("profitAndLoss") or 0) for t in fills) - sum((t.get("fees") or 0) + (t.get("commissions") or 0) for t in fills)


def entry_blocked(pnl, rules, risk):
    """No new entry for the rest of the day once the account hits its daily loss stop (dll) or, during the
    evaluation phase, its daily profit stop (day_target). Both act on the account's realised P&L for the day."""
    dll, cap = rules.get("dll"), rules.get("day_target")
    return (bool(dll) and pnl <= -(dll - risk)) or (bool(cap) and pnl >= cap)


class Executor:
    def __init__(self, client, accounts):
        self.client = client
        self.accounts = accounts
        self.contracts = {s["market"]: client.contract(s["market"]) for s in EXECUTOR["strategies"]}
        self.state = json.loads(STATE.read_text()) if STATE.exists() else {}
        self.hist = {}
        self.errors = {}

    def save(self):
        STATE.write_text(json.dumps(self.state))

    def history(self, market, day):
        if (market, day) not in self.hist:
            self.hist[(market, day)] = history(self.client, self.contracts[market], market, day)
        return self.hist[(market, day)]

    def position(self, account, contract):
        return next((p for p in self.client.positions(account) if p["contractId"] == contract["id"] and p["size"]), None)

    def account_flat(self, account):
        """True only when the whole account is flat across every strategy's contract: no open position and no
        working order anywhere. Enforces the global single-position rule, so at most one entry/stop/target is live.
        opened_this_tick blocks a second strategy from entering in the same 5-minute cycle before the fill shows."""
        if getattr(self, "opened_this_tick", False):
            return False
        cids = {c["id"] for c in self.contracts.values()}
        if any(p.get("contractId") in cids and p.get("size") for p in self.client.positions(account)):
            return False
        return not any(o.get("contractId") in cids and o.get("status") in WORKING for o in self.client.open_orders(account))

    def step(self, s, now):
        market, contract, account = s["market"], self.contracts[s["market"]], self.accounts[s["id"]]
        day = now.astimezone(ET).date()
        start, end = window(market, day)
        if not (start < now <= end + timedelta(minutes=10)) or day.weekday() > 4 or STOP.exists():
            if self.position(account, contract):
                self.client.close(account, contract["id"])
                log(f"{s['id']} closed ({'STOP' if STOP.exists() else 'outside session'})")
            return
        day_state = self.state.setdefault(day.isoformat(), {}).setdefault(s["id"], {"slot": -1, "entries": 0, "orders": []})
        a, t = frame(self.client.bars(contract["id"], start, now), market, day, now)
        if a is None or t <= day_state["slot"]:
            return
        r = evaluate(s, a, self.history(market, day), day, contract["tickSize"])
        pos = self.position(account, contract)
        last = t >= len(a) - 1
        if pos:
            d = 1 if pos["type"] == LONG else -1
            protected = any(o["contractId"] == contract["id"] and o.get("status") in WORKING for o in self.client.open_orders(account))
            rule = r is not None and (r[2][t] if d > 0 else r[3][t])
            if last or rule or not protected:
                self.client.close(account, contract["id"])
                log(f"{s['id']} closed ({'session end' if last else 'rule' if rule else 'no stop working'})")
        elif r is not None and not last and day_state["entries"] < r[6] and self.account_flat(account):
            el, es, dist, tr = r[0][t], r[1][t], float(r[4][t]), float(r[5])
            # Account-wide realised P&L since midnight ET, so the daily caps hold across every strategy's market.
            pnl = day_loss(self.client, account, datetime.combine(day, datetime.min.time(), ET))
            blocked = entry_blocked(pnl, EXECUTOR["rules"], EXECUTOR["risk"])
            if (el or es) and dist > contract["tickSize"] and not blocked:
                n = size(market, dist, contract)
                if n >= 1:
                    sl = max(1, round(dist / contract["tickSize"]))
                    tp = round(tr * dist / contract["tickSize"]) if tr < INF else None
                    oid = self.client.place(account, contract["id"], 0 if el else 1, n, -sl if el else sl, (tp if el else -tp) if tp else None)
                    self.opened_this_tick = True
                    day_state["entries"] += 1
                    day_state["orders"].append({"slot": t, "dir": 1 if el else -1, "size": n, "signal": float(a[t, 3]),
                                                "dist": dist, "order": oid, "at": now.isoformat()})
                    log(f"{s['id']} {'long' if el else 'short'} {n} @ market, stop {sl} ticks, target {tp} ticks")
        day_state["slot"] = t
        day_state["frame"] = {"last": t, "bars": a[:t + 1].tolist()}
        self.save()

    def run(self):
        while True:
            now = datetime.now(timezone.utc)
            self.opened_this_tick = False  # reset each cycle; one entry per cycle at most (global gate)
            for s in EXECUTOR["strategies"]:
                try:
                    self.step(s, now)
                    self.errors.pop(s["id"], None)
                except (TopstepXError, OSError, ValueError, KeyError) as e:
                    self.errors[s["id"]] = f"{type(e).__name__}: {e}"
                    log(f"{s['id']} error: {e}")
            try:
                publish(report(self, now))
            except (TopstepXError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
                log(f"report error: {e}")
            nxt = (now + timedelta(minutes=5)).replace(second=15, microsecond=0)
            nxt -= timedelta(minutes=nxt.minute % 5)
            time.sleep(max(5.0, (nxt - datetime.now(timezone.utc)).total_seconds()))


def combine(daily, rules=None):
    f = rules or FIRMS["topstep"]
    bal = peak = best = 0.0
    for d, pnl in daily:
        bal += pnl
        best = max(best, pnl)
        if bal <= min(peak - f["mll"], 0.0):
            return {"status": "failed", "balance": round(bal, 2), "on": d}
        peak = max(peak, bal)
        if bal >= f["target"] and best < f["consistency"] * bal:
            return {"status": "passed", "balance": round(bal, 2), "on": d}
    return {"status": "active", "balance": round(bal, 2), "floor": round(min(peak - f["mll"], 0.0), 2), "target": f["target"],
            "best_day": round(best, 2)}


def report(ex, now):
    out = {"generated": now.isoformat(), "strategies": [], "stopped": STOP.exists()}
    strategies = EXECUTOR["strategies"]
    rules = EXECUTOR["rules"]
    # One real account for every strategy, so the account-level figures are computed once, not per strategy.
    account = ex.accounts[strategies[0]["id"]]
    all_rt = roundtrips(ex.client.trades(account, now - timedelta(days=60)))
    # Account-level realised P&L across every strategy/contract, so the counter represents the real account.
    acct_daily = {}
    for x in all_rt:
        dd = parse(x["opened"]).astimezone(ET).date().isoformat()
        acct_daily[dd] = round(acct_daily.get(dd, 0.0) + x["gross"] - x["fees"], 2)
    bal = next((x.get("balance") for x in ex.client.accounts() if x["id"] == account), None)
    start = rules.get("start", 100000.0)
    net = round((bal - start) if bal is not None else sum(acct_daily.values()), 2)
    cr = combine(sorted(acct_daily.items()), rules)
    if bal is not None:
        cr["balance"] = net
    real_days = [[d, v] for d, v in sorted(acct_daily.items())]
    label = f"Practice {chr(65 + sorted(set(ex.accounts.values())).index(account))}"
    # The single live position, on whichever contract currently holds it (the global gate keeps it to one).
    # upnl is the position's own unrealised market result: size x (latest close - entry) x point value, signed by side.
    today = now.astimezone(ET).date().isoformat()
    live_pos = None
    for mk, c in ex.contracts.items():
        p = ex.position(account, c)
        if p:
            d = 1 if p["type"] == LONG else -1
            owner = next((st for st in strategies if st["market"] == mk), None)
            bars = ((ex.state.get(today, {}).get(owner["id"]) if owner else None) or {}).get("frame", {}).get("bars")
            mark = float(bars[-1][3]) if bars else None
            upnl = round(d * p["size"] * (mark - p["averagePrice"]) * (c["tickValue"] / c["tickSize"]), 2) if mark is not None else None
            live_pos = {"dir": d, "size": p["size"], "price": p["averagePrice"], "market": mk, "upnl": upnl}
            break
    for i, s in enumerate(strategies):
        contract = ex.contracts[s["market"]]
        tick, pv = contract["tickSize"], contract["tickValue"] / contract["tickSize"]
        cost = COMMISSION["topstep"][s["market"]]
        real = [x for x in all_rt if x["contract"] == contract["id"]]
        trades, sim_daily = [], {}
        for day, st in sorted(ex.state.items()):
            mine = st.get(s["id"])
            if not mine or "frame" not in mine:
                continue
            d = date.fromisoformat(day)
            last = mine["frame"]["last"]
            full = pad(np.array(mine["frame"]["bars"], float), slots(s["market"], d))
            r = evaluate(s, full, ex.history(s["market"], d), d, tick)
            sims = [x for x in (lab.simulate(full, [r], tick) if r is not None else []) if x[2] <= last]
            opened = [x for x in real if parse(x["opened"]).astimezone(ET).date() == d]
            for o in mine["orders"]:
                at = parse(o["at"])
                sim = next((x for x in sims if x[1] == o["slot"]), None)
                rt = next((x for x in opened if timedelta(minutes=-1) <= parse(x["opened"]) - at <= timedelta(minutes=5)), None)
                row = {"day": day, "dir": o["dir"], "size": o["size"], "signal": o["signal"], "at": o["at"]}
                if sim:
                    _, _, _, dr, en, ex_, _, _, _ = sim
                    row["sim"] = {"entry": en, "exit": ex_, "net": round(o["size"] * (dr * (ex_ - en) * pv - 2 * SLIPPAGE_TICKS * tick * pv - cost), 2)}
                    sim_daily[day] = sim_daily.get(day, 0.0) + row["sim"]["net"]
                if rt:
                    row["real"] = {"entry": rt["entry"], "exit": rt["exit"], "net": round(rt["gross"] - rt["fees"], 2), "fees": rt["fees"],
                                   "slip_in": round(o["dir"] * (rt["entry"] - o["signal"]) / tick, 1)}
                trades.append(row)
        # strategies[0] is the account view the widget reads, so it carries the one live position wherever it
        # is; the others carry their own contract's position (null unless they happen to own the open trade).
        if i == 0:
            position = live_pos
        else:
            p = ex.position(account, contract)
            position = {"dir": 1 if p["type"] == LONG else -1, "size": p["size"], "price": p["averagePrice"]} if p else None
        out["strategies"].append({
            "id": s["id"], "family": s["family"], "market": s["market"], "params": s["params"], "account": label,
            "balance": bal, "contract": contract.get("name"), "position": position,
            "trades": trades[-40:], "real_net": net, "sim_net": round(sum(sim_daily.values()), 2),
            "real_days": real_days,
            "combine_real": cr, "combine_sim": combine(sorted(sim_daily.items()), rules),
            "error": ex.errors.get(s["id"]),
        })
    return out


def publish(summary):
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / "summary.json"
    f.write_text(json.dumps(summary, separators=(",", ":")))
    git = lambda *a: subprocess.run(["git", "-C", str(OUT), "-c", "user.name=propfarm-exec", "-c", "user.email=propfarm-exec@users.noreply.github.com", *a], check=True, capture_output=True, text=True)
    if not (OUT / ".git").exists():
        git("init", "-q", "-b", "exec")
        git("remote", "add", "origin", EXECUTOR["remote"])
    # Push with the configured gh account's token when the active account can't write. The token lives only
    # in the local .git/config (chmod 600) and never in argv, so it stays out of the log on a failed push.
    url = EXECUTOR["remote"]
    acct = EXECUTOR.get("git_account")
    if acct:
        try:
            tok = subprocess.run(["gh", "auth", "token", "-u", acct], capture_output=True, text=True).stdout.strip()
        except OSError:
            tok = ""  # gh not on launchd's PATH: fall back to the plain remote
        if tok:
            url = EXECUTOR["remote"].replace("https://", f"https://x-access-token:{tok}@", 1)
    # Plain run, no check: a failure here must not raise an exception that would carry the token into the log.
    subprocess.run(["git", "-C", str(OUT), "remote", "set-url", "origin", url], capture_output=True)
    try:
        os.chmod(OUT / ".git" / "config", 0o600)
    except OSError:
        pass
    git("add", "-A")
    today = datetime.now(timezone.utc).date().isoformat()
    has_head = subprocess.run(["git", "-C", str(OUT), "rev-parse", "-q", "--verify", "HEAD"], capture_output=True).returncode == 0
    amend = has_head and git("log", "-1", "--format=%cs").stdout.strip() == today
    git("commit", "-q", "--allow-empty", *(["--amend"] if amend else []), "-m", f"exec {today}")
    git("push", "-q", "-f", "origin", "HEAD:exec")


def settings():
    values = {k.strip(): v.strip() for k, v in
              (line.split("=", 1) for line in (HOME / "topstepx.env").read_text().splitlines()
               if "=" in line and not line.lstrip().startswith("#"))}
    for k in ("TOPSTEPX_USERNAME", "TOPSTEPX_PASSWORD"):
        if values.get(k):
            os.environ[k] = values[k]
    return values


def make_client():
    from . import headless_auth
    return Client(headless_auth.fetch_jwt)


def resolve(client, values):
    account = int(values.get("TOPSTEPX_ACCOUNT_ID", "0") or 0)
    accounts = {a["id"]: a for a in client.accounts()}
    if account not in accounts:
        raise SystemExit(f"TOPSTEPX_ACCOUNT_ID={account} niet gevonden; beschikbaar: "
                         + ", ".join(f"{a['name']} (id {a['id']})" for a in accounts.values()))
    return {s["id"]: account for s in EXECUTOR["strategies"]}


def main():
    import sys
    from . import headless_auth
    values = settings()
    if sys.argv[1:] == ["login"]:
        headless_auth.fetch_jwt(force=True)
        print("ingelogd, sessie opgeslagen")
        return
    client = make_client()
    if sys.argv[1:] == ["check"]:
        for a in client.accounts():
            print(f"{a['name']}  balance {a.get('balance')}  canTrade {a.get('canTrade')}")
        for s in EXECUTOR["strategies"]:
            c = client.contract(s["market"])
            print(f"{s['id']}: {c['name']} tick {c['tickSize']} value {c['tickValue']}")
        resolve(client, values)
        print("ok")
        return
    Executor(client, resolve(client, values)).run()


if __name__ == "__main__":
    main()
