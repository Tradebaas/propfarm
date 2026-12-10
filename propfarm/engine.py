from datetime import date, timedelta
from zoneinfo import ZoneInfo

import numpy as np

from .config import BANKROLL, COMMISSION, FIRMS, LEARN, MARKETS, MINI_COMMISSION, SLIPPAGE_TICKS, STREAMS
from .learn import Learner
from .strategies import build

ET = ZoneInfo("America/New_York")


def trading_day(ts):
    return (ts.astimezone(ET) + timedelta(hours=7)).date()


def slippage(market):
    return SLIPPAGE_TICKS * MARKETS[market]["tick"]


def commission(market, firm=None):
    rates = [COMMISSION[f].get(market, COMMISSION["topstep"][market]) for f in ([firm] if firm else COMMISSION)]
    return max(rates)


def fees(market, firm, n):
    mini, k = MINI_COMMISSION[firm].get(market), MARKETS[market].get("ratio", 10)
    if mini is None:
        return n * commission(market, firm)
    return (n // k) * mini + (n % k) * commission(market, firm)


def costs(market):
    return slippage(market), commission(market) / MARKETS[market]["pv"]


class Account:
    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.__dict__.setdefault("trade_costs", 0.0)

    @classmethod
    def new(cls, id, firm, stream, day, risk):
        return cls(id=id, firm=firm, stream=stream, opened=day.isoformat(), risk=risk, phase="eval",
                   status="active", B=0.0, peak=0.0, day_pnl=0.0, day_start=0.0, best_day=0.0,
                   win_days=0, cycle=0.0, cycle_best=0.0, payouts=[], dll_hit=False, pos=None,
                   trades=0, days_traded=0, traded_today=False, cost=0.0, next_rebill=None,
                   funded_on=None, closed_on=None, reason=None, history=[])

    @property
    def market(self):
        return self.stream.split(":")[1]

    @property
    def rules(self):
        return FIRMS[self.firm]

    def floor(self):
        f = self.rules
        if self.firm == "topstep":
            if self.phase == "funded" and self.payouts:
                return 0.0
            return min(self.peak - f["mll"], f["eval_lock"])
        return min(self.peak - f["mll"], f["eval_lock"] if self.phase == "eval" else f["lock"])

    def tier(self):
        return next(t for t in self.rules["funded_tiers"] if self.day_start < t[0])

    def dll(self):
        if "dll" not in self.rules:
            return None
        return self.tier()[2] if self.phase == "funded" else self.rules["dll"]

    def max_contracts(self):
        f = self.rules
        if self.phase == "eval":
            minis = f["eval_max_minis"]
        elif self.firm == "topstep":
            minis = next(n for lim, n in f["scaling"] if self.day_start < lim)
        else:
            minis = self.tier()[1]
        m = MARKETS[self.market]
        return minis * m.get("ratio", 10 if m["micro"] else 1)

    def _unreal(self, price):
        p = self.pos
        return p["dir"] * (price - p["entry"]) * MARKETS[self.market]["pv"] * p["n"]

    def _close(self, price, reason, day):
        m = MARKETS[self.market]
        p = self.pos
        side = slippage(self.market) * m["pv"] * p["n"]
        slip = 2 * side
        comm = fees(self.market, self.firm, p["n"])
        gross = p["dir"] * (price - p["entry"]) * m["pv"] * p["n"] + side
        pnl = gross - slip - comm
        self.B += pnl
        self.day_pnl += pnl
        self.trade_costs += slip + comm
        self.pos = None
        return {"pnl": round(pnl, 2), "gross": round(gross, 2), "commission": round(comm, 2), "slippage": round(slip, 2),
                "n": p["n"], "dir": p["dir"], "entry": p["entry"], "exit": price, "reason": reason}

    def _fail(self, day, reason):
        self.status, self.reason, self.closed_on, self.pos = "failed", reason, day.isoformat(), None

    def on_bar(self, bar, events, day):
        if self.status != "active":
            return []
        out = []
        if self.pos:
            stop_fill = next((e["price"] for e in events if e["type"] == "exit" and e["reason"] == "stop"), None)
            worst = bar["l"] if self.pos["dir"] > 0 else bar["h"]
            if stop_fill is not None:
                worst = stop_fill
            floor = self.floor()
            if self.B + self._unreal(worst) <= floor:
                self.day_pnl += floor - self.B
                self.B = floor
                self.pos = None
                self._fail(day, "max loss limit")
                return [{"type": "breach", "reason": "max loss limit"}]
            dll = self.dll()
            if dll and self.day_pnl + self._unreal(worst) <= -dll:
                loss = -dll - self.day_pnl
                self.B += loss
                self.day_pnl = -dll
                self.pos, self.dll_hit = None, True
                out.append({"type": "dll", "pnl": round(loss, 2)})
        for e in events:
            if e["type"] == "exit" and self.pos:
                out.append({"type": "trade", **self._close(e["price"], e["reason"], day)})
            elif e["type"] == "stop" and self.pos:
                self.pos["stop"] = e["stop"]
            elif e["type"] == "enter" and not self.pos and not self.dll_hit:
                self._open(e)
        return out

    def _open(self, e):
        m = MARKETS[self.market]
        slip = slippage(self.market)
        entry = e["price"] + e["dir"] * slip
        dist = abs(entry - e["stop"]) + slip
        room = self.B - self.floor()
        risk = min(self.risk[self.phase], 0.8 * room)
        if self.dll():
            risk = min(risk, 0.8 * (self.dll() + self.day_pnl))
        n = min(int(risk // (dist * m["pv"] + commission(self.market, self.firm))), self.max_contracts())
        if n >= 1:
            self.pos = {"dir": e["dir"], "n": n, "entry": entry, "stop": e["stop"]}
            self.trades += 1
            self.traded_today = True

    def settle(self, day):
        f = self.rules
        ev = []
        if self.status not in ("active", "pending"):
            return ev
        if self.traded_today:
            self.days_traded += 1
        self.peak = max(self.peak, self.B)
        self.history.append([day.isoformat(), round(self.B, 2)])
        if self.phase == "eval" and self.status == "active":
            self.best_day = max(self.best_day, self.day_pnl)
            ok = self.B >= f["target"]
            if self.firm == "topstep":
                ok &= self.best_day < f["consistency"] * self.B
            if ok:
                self.status = "pending"
                ev.append({"type": "pass"})
            elif self.firm == "apex" and day >= date.fromisoformat(self.opened) + timedelta(days=f["access_days"]):
                self.status, self.reason, self.closed_on = "expired", "30-day access ended", day.isoformat()
                ev.append({"type": "expire"})
        elif self.phase == "funded":
            self.cycle += self.day_pnl
            self.cycle_best = max(self.cycle_best, self.day_pnl)
            if self.day_pnl >= f["win_day"]:
                self.win_days += 1
            amt = self._payout_amount()
            if amt:
                self.B -= amt
                self.payouts.append([day.isoformat(), round(amt, 2), round(amt * f["funded_split"], 2)])
                self.win_days, self.cycle, self.cycle_best = 0, 0.0, 0.0
                ev.append({"type": "payout", "gross": round(amt, 2), "net": round(amt * f["funded_split"], 2)})
                if self.firm == "apex" and len(self.payouts) == len(f["ladder"]):
                    self.status, self.reason, self.closed_on = "graduated", "six payouts", day.isoformat()
        self.day_pnl, self.day_start, self.dll_hit, self.traded_today = 0.0, self.B, False, False
        return ev

    def _payout_amount(self):
        f = self.rules
        if self.win_days < f["win_days"]:
            return 0.0
        if self.firm == "topstep":
            if self.payouts and self.cycle <= 0:
                return 0.0
            amt = min(f["payout_cap"], f["payout_frac"] * self.B)
        else:
            if self.B < f["min_balance"] or self.cycle_best >= f["consistency"] * self.cycle:
                return 0.0
            amt = min(f["ladder"][len(self.payouts)], self.B - f["safety_net"])
        return round(amt, 2) if amt >= f["payout_min"] else 0.0

    def activate(self, day):
        self.phase, self.status, self.funded_on = "funded", "active", day.isoformat()
        self.B = self.peak = self.day_start = 0.0
        self.best_day = 0.0
        self.win_days, self.cycle, self.cycle_best = 0, 0.0, 0.0


class Portfolio:
    def __init__(self, state=None):
        s = state or {}
        self.cash = s.get("cash", BANKROLL["start_cash"])
        self.accounts = [Account(**a) for a in s.get("accounts", [])]
        self.next_id = s.get("next_id", 1)
        self.current_day = date.fromisoformat(s["current_day"]) if s.get("current_day") else None
        self.start_day = s.get("start_day")
        self.budget = s.get("budget", 0.0)
        self.budget_week = s.get("budget_week")
        self.last_ts = s.get("last_ts")
        self.events = s.get("events", [])
        self.daily = s.get("daily", [])
        self.totals = s.get("totals", {"fees": 0.0, "payouts": 0.0})
        self.sizing = s.get("sizing", {})
        self.live_start = s.get("live_start")
        self.learner = Learner(STREAMS)
        self.new_trades = []
        self.rng = None

    def state(self):
        return {"cash": round(self.cash, 2), "accounts": [vars(a) for a in self.accounts], "next_id": self.next_id,
                "current_day": self.current_day.isoformat() if self.current_day else None, "start_day": self.start_day,
                "budget": self.budget, "budget_week": self.budget_week, "last_ts": self.last_ts,
                "live_start": self.live_start, "events": self.events, "daily": self.daily, "totals": self.totals, "sizing": self.sizing}

    def log(self, day, kind, acct=None, **kw):
        e = {"day": day.isoformat(), "type": kind, **kw}
        if acct:
            e.update(account=acct.id, firm=acct.firm, stream=acct.stream)
        self.events.append(e)

    def pay(self, amount, day, what, acct=None):
        if self.cash < amount:
            return False
        self.cash -= amount
        self.totals["fees"] += amount
        self.log(day, "fee", acct, amount=amount, what=what)
        return True

    def pass_rate(self, firm):
        a0, b0 = LEARN["pass_prior"]
        acc = [a for a in self.accounts if a.firm == firm]
        passed = sum(a.phase == "funded" or a.status == "pending" for a in acc)
        done = passed + sum(a.phase == "eval" and a.status in ("failed", "expired") for a in acc)
        return (a0 + passed) / (a0 + b0 + done)

    def load(self, firm):
        acc = [a for a in self.accounts if a.firm == firm]
        funded = sum(a.status in ("active", "pending") and (a.phase == "funded" or a.status == "pending") for a in acc)
        evals = sum(a.status == "active" and a.phase == "eval" for a in acc)
        return funded + self.pass_rate(firm) * evals

    def begin(self, day):
        self.rng = np.random.default_rng(int(day.strftime("%Y%m%d")))
        week = f"{day.isocalendar().year}-W{day.isocalendar().week:02d}"
        if week != self.budget_week:
            self.budget_week, self.budget = week, BANKROLL["weekly_budget_frac"] * self.cash
            self.sizing = {}
        for a in self.accounts:
            if a.status == "active" and a.B - a.floor() < BANKROLL["min_room"]:
                a.status, a.closed_on = "failed", day.isoformat()
                a.reason = "opgegeven: te dicht op max loss" if a.phase == "eval" else "buffer na uitbetaling op"
                self.log(day, "fail", a, reason=a.reason)
            if a.status == "pending":
                self._activate(a, day)
            if a.firm == "topstep" and a.phase == "eval" and a.status == "active" and day.isoformat() >= a.next_rebill:
                if self.pay(FIRMS["topstep"]["eval_price"], day, "rebill", a):
                    a.cost += FIRMS["topstep"]["eval_price"]
                    a.next_rebill = (day + timedelta(days=FIRMS["topstep"]["rebill_days"])).isoformat()
                else:
                    a.status, a.reason, a.closed_on = "expired", "no cash for rebill", day.isoformat()
        open_firms = ["topstep", "apex"]
        while open_firms:
            for firm in list(open_firms):
                f = FIRMS[firm]
                ok = self.load(firm) < f["max_funded"] and self.budget >= f["eval_price"] and self.cash >= f["eval_price"] + f["activation"]
                if not ok or not self._buy(firm, day):
                    open_firms.remove(firm)

    def _activate(self, a, day):
        f = FIRMS[a.firm]
        funded = sum(x.firm == a.firm and x.phase == "funded" and x.status == "active" for x in self.accounts)
        if funded >= f["max_funded"]:
            return
        if f["activation"] and not self.pay(f["activation"], day, "activation", a):
            return
        a.cost += f["activation"]
        a.activate(day)
        self.log(day, "funded", a)

    def _buy(self, firm, day):
        stream = self.learner.choose_stream(firm, self.accounts, self.rng)
        if stream is None:
            return False
        key = f"{firm}|{stream}"
        if key not in self.sizing:
            self.sizing[key] = self.learner.sizing(firm, stream)
        size = self.sizing[key]
        if size["ev"] <= 25:
            return False
        a = Account.new(f"{'T' if firm == 'topstep' else 'A'}{self.next_id:03d}", firm, stream, day,
                        {"eval": size["eval"], "funded": size["funded"]})
        self.next_id += 1
        price = FIRMS[firm]["eval_price"]
        self.pay(price, day, "evaluation", a)
        self.budget -= price
        a.cost = price
        if firm == "topstep":
            a.next_rebill = (day + timedelta(days=FIRMS[firm]["rebill_days"])).isoformat()
        self.accounts.append(a)
        self.log(day, "buy", a, risk=a.risk, ev=round(size["ev"], 1))
        return True

    def settle(self, day):
        for a in self.accounts:
            for ev in a.settle(day):
                if ev["type"] == "payout":
                    self.cash += ev["net"]
                    self.totals["payouts"] += ev["net"]
                    self.log(day, "payout", a, gross=ev["gross"], net=ev["net"])
                elif ev["type"] == "pass":
                    self.log(day, "pass", a, balance=round(a.B, 2))
                elif ev["type"] == "expire":
                    self.log(day, "expire", a, balance=round(a.B, 2))
        self.daily.append({"day": day.isoformat(), "cash": round(self.cash, 2),
                           "fees": round(self.totals["fees"], 2), "payouts": round(self.totals["payouts"], 2)})

    def run(self, bars, live_start, now):
        stream_by_market = {}
        strategies = {s: build(s) for s in STREAMS}
        for s in STREAMS:
            stream_by_market.setdefault(s.split(":")[1], []).append(s)
        rows = []
        for market, df in bars.items():
            if market not in stream_by_market:
                continue
            df = df.assign(v=df["v"].fillna(0))
            for ts, b in zip(df.index, df[["o", "h", "l", "c", "v"]].to_dict("records")):
                rows.append((ts, market, b))
        rows.sort(key=lambda r: (r[0], r[1]))
        last = self.last_ts
        for ts, market, bar in rows:
            day = trading_day(ts)
            fresh = (last is None or ts.isoformat() > last) and ts >= live_start
            if fresh:
                if self.current_day is None:
                    self.current_day, self.start_day = day, day.isoformat()
                    self.begin(day)
                elif day > self.current_day:
                    self.settle(self.current_day)
                    self.current_day = day
                    self.begin(day)
            for stream in stream_by_market[market]:
                events = strategies[stream].on_bar(ts, bar)
                self.learner.shadow(stream, events, ts.isoformat(), day.isoformat(), lambda m=market: costs(m))
                if not fresh:
                    continue
                for a in self.accounts:
                    if a.stream == stream and a.status == "active":
                        for out in a.on_bar(bar, events, day):
                            if out["type"] == "breach":
                                self.log(day, "fail", a, reason=out["reason"])
                            elif out["type"] == "dll":
                                self.log(day, "dll", a, pnl=out["pnl"])
                            elif out["type"] == "trade":
                                self.new_trades.append({"ts": ts.isoformat(), "day": day.isoformat(), "account": a.id,
                                                        "firm": a.firm, "phase": a.phase, "stream": stream, **out})
            if fresh:
                self.last_ts = ts.isoformat()
        settled = trading_day(now - timedelta(minutes=30))
        if self.current_day and settled > self.current_day:
            self.settle(self.current_day)
            self.current_day = settled
            self.begin(self.current_day)
