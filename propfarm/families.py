import numpy as np
import pandas as pd

INF = 1e9

CATEGORY = {
    "noise_area": "momentum", "orb": "momentum", "vwap_trend": "momentum", "afternoon": "momentum",
    "close_momentum": "momentum", "prior_break": "momentum",
    "gap": "reversion", "reversal": "reversion", "vwap_revert": "reversion", "pd_fade": "reversion", "extreme_fade": "reversion",
    "engulfing": "pattern", "inside_bar": "pattern", "pin_bar": "pattern", "three_bar": "pattern", "nr": "pattern",
    "ema_cross": "indicator", "rsi": "indicator", "bollinger": "indicator", "macd": "indicator", "donchian": "indicator",
    "adx": "indicator", "stoch": "indicator", "supertrend": "indicator",
    "vol_breakout": "volume", "vol_climax": "volume", "rvol_trend": "volume",
    "session_drift": "calendar", "tom": "calendar", "dow": "calendar",
    "daily_bias": "sentiment",
}

SPACE = {
    "noise_area": {"k": [0.75, 1.0, 1.5], "lookback": [14], "step": [30, 60], "vwap": [1, 0]},
    "orb": {"minutes": [5, 15, 30, 60], "mode": ["first_bar", "breakout"], "target_r": [1, 2, INF], "half_stop": [0, 1]},
    "vwap_trend": {"start": [15, 60], "step": [5, 30], "band": [0.0, 0.25]},
    "afternoon": {"k": [0.0, 0.5], "frac": [0.5, 0.7], "stop_k": [1.0, 3.0]},
    "close_momentum": {"signal": [0, 30], "hold": [30, 60], "stop_mult": [1.5, 6.0]},
    "prior_break": {"stop_k": [0.5, 1.0], "target_r": [2, INF]},
    "gap": {"min_gap": [0.25, 1.0], "fade": [1, 0], "stop_frac": [0.5, 1.0], "exit_min": [60, INF]},
    "reversal": {"at": [30, 60], "k": [0.5, 1.0], "stop_k": [0.5, 1.0]},
    "vwap_revert": {"band": [0.5, 1.0], "stop_k": [0.5, 1.0]},
    "pd_fade": {"target_r": [1, 2]},
    "extreme_fade": {"frac": [0.6, 0.8], "k": [1.0, 1.5], "stop_k": [0.5, 1.0]},
    "engulfing": {"tf": [15, 30], "mode": ["reversal", "continuation"], "target_r": [1.5, INF]},
    "inside_bar": {"tf": [15, 30], "target_r": [1.5, INF]},
    "pin_bar": {"tf": [15, 30], "wick": [2, 3], "target_r": [1.5, INF]},
    "three_bar": {"tf": [5, 15], "mode": ["follow", "fade"], "n": [3, 4]},
    "nr": {"n": [4, 7], "target_r": [2, INF]},
    "ema_cross": {"fast": [5, 10, 20], "slow": [20, 50, 100], "stop_k": [1.0]},
    "rsi": {"n": [7, 14], "mode": ["revert", "momentum"]},
    "bollinger": {"n": [20, 40], "mode": ["fade", "squeeze"]},
    "macd": {"scale": [1, 3]},
    "donchian": {"n": [20, 55]},
    "adx": {"level": [20, 30]},
    "stoch": {"n": [14, 28]},
    "supertrend": {"mult": [2, 3]},
    "vol_breakout": {"mult": [2, 3], "target_r": [2, INF]},
    "vol_climax": {"mult": [2, 3]},
    "rvol_trend": {"at": [30, 60], "mode": ["high_follow", "low_fade"]},
    "session_drift": {"segment": ["open", "midday", "close"], "dir": [1, -1]},
    "tom": {"dir": [1, -1]},
    "dow": {"day": ["mon", "tue", "wed", "thu", "fri"], "dir": [1, -1]},
    "daily_bias": {"signal": ["own_trend", "ret5", "spx_trend", "vix"], "mode": ["follow", "fade"], "at": [0, 30]},
}


def shift(x, k=1, fill=None):
    y = np.empty_like(x)
    y[:k] = x[0] if fill is None else fill
    y[k:] = x[:-k]
    return y


def ewm(x, n=None, alpha=None):
    return pd.Series(x).ewm(span=n, alpha=alpha, adjust=False).mean().to_numpy()


class Frame:
    def __init__(self, a, ctx, regime, tick):
        self.o, self.h, self.l, self.c, self.v = (a[:, i] for i in range(5))
        self.T = len(self.c)
        self.t = np.arange(self.T)
        self.m = (self.t + 1) * 5
        self.sig, self.pc, self.prof, self.last, self.ante, self.vix_ratio = (ctx[k] for k in ("sig", "pc", "prof", "last", "ante", "vix_ratio"))
        self.unit = self.sig * self.o[0]
        self.tick, self.regime, self.ranges = tick, regime, ctx["ranges"]
        prev = ctx["prev"]
        self.pdh, self.pdl = prev[:, 1].max(), prev[:, 2].min()
        self.W = {k: np.concatenate([prev[:, i], a[:, i]]) for i, k in enumerate("ohlcv")}
        cum = np.cumsum(self.v)
        tp = (self.h + self.l + self.c) / 3
        self.vwap = np.where(cum > 0, np.cumsum(tp * self.v) / np.maximum(cum, 1e-9), np.cumsum(self.c) / (self.t + 1))
        self.rvol = cum / np.where(ctx["cumvol"] > 0, ctx["cumvol"], np.nan)
        slot = np.diff(ctx["cumvol"], prepend=0)
        self.rel = self.v / np.where(slot > 0, slot, np.nan)
        self.cache = {}

    def day(self, x):
        return x[-self.T:]

    def agg(self, k):
        if k not in self.cache:
            J = self.T // k
            r = lambda x: x[:J * k].reshape(J, k)
            self.cache[k] = {"o": r(self.o)[:, 0], "h": r(self.h).max(1), "l": r(self.l).min(1), "c": r(self.c)[:, -1],
                             "idx": (np.arange(J) + 1) * k - 1}
        return self.cache[k]

    def place(self, A, mask, values=None):
        if values is None:
            x = np.zeros(self.T, bool)
            x[A["idx"][mask]] = True
        else:
            x = np.full(self.T, np.nan)
            x[A["idx"]] = values
        return x

    def at(self, t, cond=True):
        x = np.zeros(self.T, bool)
        x[t] = cond
        return x

    def atr(self, n):
        h, l, pc = self.W["h"], self.W["l"], shift(self.W["c"])
        return ewm(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc))), alpha=1 / n)


def out(S, el, es, xl=None, xs=None, dist=None, tr=INF, maxn=1):
    z = np.zeros(S.T, bool)
    return (el, es, z if xl is None else xl, z if xs is None else xs, np.broadcast_to(np.asarray(dist, float), (S.T,)), tr, maxn)


def cross(a, b):
    return (a > b) & (shift(a) <= shift(b))


def noise_area(p, S):
    prof = S.prof.get(p["lookback"])
    if prof is None:
        return None
    chk = (S.m % p["step"] == 0) & (S.m >= 30)
    ub = max(S.o[0], S.pc) * (1 + p["k"] * prof)
    lb = min(S.o[0], S.pc) * (1 - p["k"] * prof)
    up = np.maximum(ub, S.vwap) if p["vwap"] else ub
    dn = np.minimum(lb, S.vwap) if p["vwap"] else lb
    return out(S, chk & (S.c > up), chk & (S.c < dn), chk & (S.c < up), chk & (S.c > dn), S.unit, maxn=99)


def orb(p, S, minutes=None):
    n = (minutes or p["minutes"]) // 5
    rh, rl = S.h[:n].max(), S.l[:n].min()
    if p.get("mode") == "first_bar":
        d = np.sign(S.c[n - 1] - S.o[0])
        el, es = S.at(n - 1, d > 0), S.at(n - 1, d < 0)
    else:
        el, es = (S.t >= n) & (S.c > rh), (S.t >= n) & (S.c < rl)
    dist = np.where(el, S.c - rl, rh - S.c) * (0.5 if p.get("half_stop") else 1.0)
    return out(S, el, es, dist=dist, tr=p["target_r"])


def vwap_trend(p, S):
    chk = (S.m >= p["start"]) & (S.m % p["step"] == 0)
    el, es = chk & (S.c > S.vwap * (1 + p["band"] * S.sig)), chk & (S.c < S.vwap * (1 - p["band"] * S.sig))
    return out(S, el, es, chk & (S.c < S.vwap), chk & (S.c > S.vwap), S.unit, maxn=99)


def afternoon(p, S):
    te = int(p["frac"] * S.T) - 1
    mv = S.c[te] / S.o[0] - 1
    if abs(mv) <= p["k"] * S.sig or mv == 0:
        return None
    return out(S, S.at(te, mv > 0), S.at(te, mv < 0), dist=p["stop_k"] * S.unit)


def close_momentum(p, S):
    te = S.T - p["hold"] // 5 - 1
    ref = S.c[te] if p["signal"] == 0 else S.c[p["signal"] // 5 - 1]
    d = np.sign(ref / S.pc - 1)
    return out(S, S.at(te, d > 0), S.at(te, d < 0), dist=p["stop_mult"] * S.last[p["hold"]] * S.c[te])


def prior_break(p, S):
    pc = shift(S.c, fill=S.pc)
    return out(S, (S.c > S.pdh) & (pc <= S.pdh), (S.c < S.pdl) & (pc >= S.pdl), dist=p["stop_k"] * S.unit, tr=p["target_r"])


def gap(p, S):
    g = S.o[0] - S.pc
    if abs(g) <= p["min_gap"] * S.sig * S.pc:
        return None
    d = -np.sign(g) if p["fade"] else np.sign(g)
    dist = p["stop_frac"] * abs(g)
    tr = abs(S.c[0] - S.pc) / dist if p["fade"] else 2.0
    x = S.m >= p["exit_min"]
    return out(S, S.at(0, d > 0), S.at(0, d < 0), x, x, dist, tr)


def reversal(p, S):
    te = p["at"] // 5 - 1
    mv = S.c[te] / S.o[0] - 1
    if abs(mv) <= p["k"] * S.sig:
        return None
    return out(S, S.at(te, mv < 0), S.at(te, mv > 0), S.c >= S.vwap, S.c <= S.vwap, p["stop_k"] * S.unit)


def vwap_revert(p, S):
    dev, ok = (S.c - S.vwap) / S.unit, S.m >= 30
    return out(S, ok & (dev < -p["band"]), ok & (dev > p["band"]), S.c >= S.vwap, S.c <= S.vwap, p["stop_k"] * S.unit, maxn=2)


def pd_fade(p, S):
    el, es = (S.l < S.pdl) & (S.c > S.pdl), (S.h > S.pdh) & (S.c < S.pdh)
    return out(S, el, es, dist=np.where(el, S.c - S.l, S.h - S.c) + 0.1 * S.unit, tr=p["target_r"])


def extreme_fade(p, S):
    te = int(p["frac"] * S.T) - 1
    mv = (S.c[te] / S.o[0] - 1) / S.sig
    if abs(mv) <= p["k"]:
        return None
    return out(S, S.at(te, mv < 0), S.at(te, mv > 0), dist=p["stop_k"] * S.unit)


def engulfing(p, S):
    A = S.agg(p["tf"] // 5)
    body, po, pl, ph = A["c"] - A["o"], shift(A["o"]), shift(A["l"]), shift(A["h"])
    bull = (shift(body) < 0) & (body > 0) & (A["c"] > po)
    bear = (shift(body) > 0) & (body < 0) & (A["c"] < po)
    ref = S.o[0] if p["mode"] == "reversal" else S.vwap[A["idx"]]
    side = -1 if p["mode"] == "reversal" else 1
    bull, bear = bull & (side * (A["c"] - ref) > 0), bear & (side * (A["c"] - ref) < 0)
    dist = np.where(bull, A["c"] - np.minimum(A["l"], pl), np.maximum(A["h"], ph) - A["c"])
    return out(S, S.place(A, bull), S.place(A, bear), dist=S.place(A, None, dist), tr=p["target_r"])


def inside_bar(p, S):
    A = S.agg(p["tf"] // 5)
    inside = (A["h"] < shift(A["h"])) & (A["l"] > shift(A["l"]))
    if not inside.any():
        return None
    j = int(np.argmax(inside))
    hi, lo, after = A["h"][j - 1], A["l"][j - 1], S.t > A["idx"][j]
    el, es = after & (S.c > hi), after & (S.c < lo)
    return out(S, el, es, dist=np.where(el, S.c - lo, hi - S.c), tr=p["target_r"])


def pin_bar(p, S):
    A = S.agg(p["tf"] // 5)
    top, bot = np.maximum(A["o"], A["c"]), np.minimum(A["o"], A["c"])
    body = np.maximum(top - bot, S.tick)
    hammer = (bot - A["l"] >= p["wick"] * body) & (A["l"] <= np.minimum.accumulate(A["l"]))
    star = (A["h"] - top >= p["wick"] * body) & (A["h"] >= np.maximum.accumulate(A["h"]))
    dist = np.where(hammer, A["c"] - A["l"], A["h"] - A["c"]) + 0.05 * S.unit
    return out(S, S.place(A, hammer), S.place(A, star), dist=S.place(A, None, dist), tr=p["target_r"])


def three_bar(p, S):
    A = S.agg(p["tf"] // 5)
    up, dn = A["c"] > A["o"], A["c"] < A["o"]
    run_up, run_dn = up.copy(), dn.copy()
    hi, lo = A["h"].copy(), A["l"].copy()
    for k in range(1, p["n"]):
        run_up &= shift(up, k, False)
        run_dn &= shift(dn, k, False)
        hi, lo = np.maximum(hi, shift(A["h"], k)), np.minimum(lo, shift(A["l"], k))
    run_up[:p["n"] - 1] = run_dn[:p["n"] - 1] = False
    el, es = (run_up, run_dn) if p["mode"] == "follow" else (run_dn, run_up)
    return out(S, S.place(A, el), S.place(A, es), dist=S.place(A, None, hi - lo), tr=1.5)


def nr(p, S):
    if len(S.ranges) < p["n"] or S.ranges[-1] > min(S.ranges[-p["n"]:]):
        return None
    return orb(p, S, minutes=30)


def ema_cross(p, S):
    if p["fast"] >= p["slow"]:
        return None
    f, s = ewm(S.W["c"], p["fast"]), ewm(S.W["c"], p["slow"])
    up, dn = S.day(cross(f, s)), S.day(cross(s, f))
    return out(S, up, dn, dn, up, p["stop_k"] * S.unit, maxn=3)


def rsi_values(S, n):
    d = np.diff(S.W["c"], prepend=S.W["c"][0])
    gain, loss = ewm(np.maximum(d, 0), alpha=1 / n), ewm(np.maximum(-d, 0), alpha=1 / n)
    return 100 - 100 / (1 + gain / np.maximum(loss, 1e-12))


def rsi(p, S):
    r = rsi_values(S, p["n"])
    lv = lambda x: np.full_like(r, x)
    if p["mode"] == "revert":
        el, es, xl, xs = cross(lv(25), r), cross(r, lv(75)), r > 50, r < 50
    else:
        el, es, xl, xs = cross(r, lv(65)), cross(lv(35), r), r < 50, r > 50
    return out(S, S.day(el), S.day(es), S.day(xl), S.day(xs), S.unit, maxn=2)


def bollinger(p, S):
    c = pd.Series(S.W["c"])
    mid, sd = c.rolling(p["n"]).mean().to_numpy(), c.rolling(p["n"]).std().to_numpy()
    c, up, lo = c.to_numpy(), mid + 2 * sd, mid - 2 * sd
    if p["mode"] == "fade":
        el, es = cross(lo, c), cross(c, up)
        return out(S, S.day(el), S.day(es), S.day(c >= mid), S.day(c <= mid), S.unit, maxn=2)
    tight = shift(sd < 0.6 * np.nanmean(sd))
    el, es = tight & cross(c, up), tight & cross(lo, c)
    return out(S, S.day(el), S.day(es), S.day(c < mid), S.day(c > mid), np.maximum(S.day(abs(c - mid)), S.tick * 2))


def macd(p, S):
    k = p["scale"]
    line = ewm(S.W["c"], 12 * k) - ewm(S.W["c"], 26 * k)
    signal = ewm(line, 9 * k)
    up, dn = S.day(cross(line, signal)), S.day(cross(signal, line))
    return out(S, up, dn, dn, up, S.unit, maxn=2)


def donchian(p, S):
    h, l, c = pd.Series(S.W["h"]), pd.Series(S.W["l"]), S.W["c"]
    hi, lo = h.rolling(p["n"]).max().shift().to_numpy(), l.rolling(p["n"]).min().shift().to_numpy()
    xh, xl = h.rolling(p["n"] // 2).max().shift().to_numpy(), l.rolling(p["n"] // 2).min().shift().to_numpy()
    return out(S, S.day(c > hi), S.day(c < lo), S.day(c < xl), S.day(c > xh), S.unit)


def adx(p, S):
    h, l = S.W["h"], S.W["l"]
    up, dn = h - shift(h), shift(l) - l
    atr = np.maximum(S.atr(14), 1e-12)
    pdi = 100 * ewm(np.where((up > dn) & (up > 0), up, 0.0), alpha=1 / 14) / atr
    mdi = 100 * ewm(np.where((dn > up) & (dn > 0), dn, 0.0), alpha=1 / 14) / atr
    a = ewm(100 * abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-12), alpha=1 / 14)
    trig = cross(a, np.full_like(a, p["level"]))
    return out(S, S.day(trig & (pdi > mdi)), S.day(trig & (mdi > pdi)), dist=S.unit)


def stoch(p, S):
    h, l = pd.Series(S.W["h"]).rolling(p["n"]).max(), pd.Series(S.W["l"]).rolling(p["n"]).min()
    k = (100 * (pd.Series(S.W["c"]) - l) / (h - l).clip(lower=1e-12)).rolling(3).mean().to_numpy()
    lv = lambda x: np.full_like(k, x)
    return out(S, S.day(cross(k, lv(20))), S.day(cross(lv(80), k)), S.day(k > 50), S.day(k < 50), 0.75 * S.unit, maxn=2)


def supertrend(p, S):
    h, l, c, atr = S.W["h"], S.W["l"], S.W["c"], S.atr(10)
    mid = (h + l) / 2
    up, lo = mid + p["mult"] * atr, mid - p["mult"] * atr
    d, line = np.ones(len(c)), lo.copy()
    for i in range(1, len(c)):
        if d[i - 1] > 0:
            line[i] = max(lo[i], line[i - 1])
            d[i] = 1 if c[i] >= line[i] else -1
        else:
            line[i] = min(up[i], line[i - 1])
            d[i] = -1 if c[i] <= line[i] else 1
        if d[i] != d[i - 1]:
            line[i] = lo[i] if d[i] > 0 else up[i]
    flip_up, flip_dn = (d > 0) & (shift(d) < 0), (d < 0) & (shift(d) > 0)
    return out(S, S.day(flip_up), S.day(flip_dn), S.day(flip_dn), S.day(flip_up), np.maximum(S.day(abs(c - line)), S.tick * 2), maxn=2)


def vol_breakout(p, S):
    pos = (S.c - S.l) / np.maximum(S.h - S.l, S.tick)
    hot = (S.rel >= p["mult"]) & (S.t >= 3)
    el = hot & (S.h >= np.maximum.accumulate(S.h)) & (pos >= 0.75)
    es = hot & (S.l <= np.minimum.accumulate(S.l)) & (pos <= 0.25)
    return out(S, el, es, dist=np.maximum(S.h - S.l, 0.25 * S.unit), tr=p["target_r"])


def vol_climax(p, S):
    pos = (S.c - S.l) / np.maximum(S.h - S.l, S.tick)
    mv = (S.c / S.o[0] - 1) / S.sig
    hot = (S.rel >= p["mult"]) & (S.t >= 3)
    el = hot & (S.l <= np.minimum.accumulate(S.l)) & (pos >= 0.5) & (mv < -1)
    es = hot & (S.h >= np.maximum.accumulate(S.h)) & (pos <= 0.5) & (mv > 1)
    return out(S, el, es, dist=np.where(el, S.c - S.l, S.h - S.c) + 0.1 * S.unit, tr=1.5)


def rvol_trend(p, S):
    te = p["at"] // 5 - 1
    rv, mv = S.rvol[te], (S.c[te] / S.o[0] - 1) / S.sig
    if p["mode"] == "high_follow":
        if not (rv >= 1.3 and abs(mv) > 0.25):
            return None
        return out(S, S.at(te, mv > 0), S.at(te, mv < 0), dist=S.unit)
    if not (rv <= 0.8 and abs(mv) > 0.5):
        return None
    return out(S, S.at(te, mv < 0), S.at(te, mv > 0), S.c >= S.vwap, S.c <= S.vwap, S.unit)


def session_drift(p, S):
    a, b = {"open": (0, 12), "midday": (int(0.35 * S.T), int(0.65 * S.T)), "close": (S.T - 13, S.T - 1)}[p["segment"]]
    x = S.t >= b
    return out(S, S.at(a, p["dir"] > 0), S.at(a, p["dir"] < 0), x, x, S.unit)


def tom(p, S):
    if S.regime["phase"] == "mid":
        return None
    return out(S, S.at(0, p["dir"] > 0), S.at(0, p["dir"] < 0), dist=1.5 * S.unit)


def dow(p, S):
    if S.regime["dow"] != p["day"]:
        return None
    return out(S, S.at(0, p["dir"] > 0), S.at(0, p["dir"] < 0), dist=1.5 * S.unit)


def daily_bias(p, S):
    if p["signal"] == "vix":
        v = S.vix_ratio
        d = 0 if v is None or 0.95 <= v <= 1.05 else (-1 if v > 1.05 else 1)
    elif p["signal"] == "ret5":
        d = np.sign(S.ante["ret5"]) if abs(S.ante["ret5"]) > S.sig else 0
    else:
        z = S.ante["trend"] if p["signal"] == "own_trend" else S.ante.get("spx_trend")
        d = 0 if z is None or abs(z) < 0.5 else np.sign(z)
    d = d if p["mode"] == "follow" else -d
    if d == 0:
        return None
    te = max(p["at"] // 5 - 1, 0)
    return out(S, S.at(te, d > 0), S.at(te, d < 0), dist=1.5 * S.unit)


def signals(family, p, S):
    f = p.get("filter")
    if f and S.regime.get(f[0]) != f[1]:
        return None
    return globals()[family](p, S)
