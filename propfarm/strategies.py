from collections import deque
from zoneinfo import ZoneInfo

from .config import MARKETS, STRATEGIES

ET = ZoneInfo("America/New_York")


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


class Session:
    def __init__(self, market):
        spec = MARKETS[market]
        self.open_min, self.close_min = _minutes(spec["open"]), _minutes(spec["close"])
        self.date = None
        self.open = None
        self.closes = {}
        self.pv = self.v = 0.0

    def offset(self, ts):
        et = ts.astimezone(ET)
        start = et.hour * 60 + et.minute
        if not (self.open_min <= start < self.close_min):
            return et.date(), None
        return et.date(), start + 5 - self.open_min

    @property
    def length(self):
        return self.close_min - self.open_min


class Strategy:
    def __init__(self, market):
        self.market = market
        self.s = Session(market)
        self.pos = 0
        self.stop = None
        self.prev_close = None
        self.last_c = None

    def _stop_hit(self, bar):
        if self.pos > 0 and bar["l"] <= self.stop:
            return min(bar["o"], self.stop)
        if self.pos < 0 and bar["h"] >= self.stop:
            return max(bar["o"], self.stop)
        return None

    def on_bar(self, ts, bar):
        events = []
        day, m = self.s.offset(ts)
        if m is None:
            return events
        if day != self.s.date:
            if self.pos:
                events.append({"type": "exit", "price": self.last_c, "reason": "session_end"})
                self.pos = 0
            self.s.date, self.s.open, self.s.closes = day, bar["o"], {}
            self.s.pv = self.s.v = 0.0
            self._start_day()
        if self.pos:
            fill = self._stop_hit(bar)
            if fill is not None:
                events.append({"type": "exit", "price": fill, "reason": "stop"})
                self.pos = 0
        self.s.closes[m] = self.last_c = bar["c"]
        vol = bar["v"] or 0.0
        self.s.pv += (bar["h"] + bar["l"] + bar["c"]) / 3 * vol
        self.s.v += vol
        events += self._signal(m, bar)
        if m == self.s.length:
            if self.pos:
                events.append({"type": "exit", "price": bar["c"], "reason": "close"})
                self.pos = 0
            self._end_day(bar["c"])
            self.prev_close = bar["c"]
        return events

    def _enter(self, d, price, stop):
        self.pos, self.stop = d, stop
        return {"type": "enter", "dir": d, "price": price, "stop": stop}

    def _start_day(self):
        pass

    def _end_day(self, close):
        pass


class NoiseArea(Strategy):
    def __init__(self, market):
        super().__init__(market)
        self.profiles = deque(maxlen=STRATEGIES["noise_area"]["lookback"])
        self.sigma = None

    def _start_day(self):
        n = len(self.profiles)
        if n < self.profiles.maxlen:
            self.sigma = None
            return
        self.sigma = {}
        for m in range(30, self.s.length + 1, 5):
            vals = [p[m] for p in self.profiles if m in p]
            if len(vals) >= n // 2:
                self.sigma[m] = sum(vals) / len(vals)

    def _end_day(self, close):
        o = self.s.open
        self.profiles.append({m: abs(c / o - 1) for m, c in self.s.closes.items()})

    def _signal(self, m, bar):
        if self.sigma is None or self.prev_close is None or m % 30 or m >= self.s.length or m not in self.sigma:
            return []
        c, sig = bar["c"], self.sigma[m]
        ub = max(self.s.open, self.prev_close) * (1 + sig)
        lb = min(self.s.open, self.prev_close) * (1 - sig)
        vwap = self.s.pv / self.s.v if self.s.v else c
        events = []
        if (self.pos > 0 and c < max(ub, vwap)) or (self.pos < 0 and c > min(lb, vwap)):
            events.append({"type": "exit", "price": c, "reason": "trail"})
            self.pos = 0
        if not self.pos:
            hard = c * self.sigma[max(self.sigma)]
            if c > max(ub, vwap):
                events.append(self._enter(1, c, c - hard))
            elif c < min(lb, vwap):
                events.append(self._enter(-1, c, c + hard))
        return events


class CloseMomentum(Strategy):
    def __init__(self, market):
        super().__init__(market)
        self.last30 = deque(maxlen=STRATEGIES["close_momentum"]["lookback"])

    def _end_day(self, close):
        ref = self.s.closes.get(self.s.length - 30)
        if ref:
            self.last30.append(abs(close / ref - 1))

    def _signal(self, m, bar):
        if m != self.s.length - 30 or self.prev_close is None or len(self.last30) < 5:
            return []
        c = bar["c"]
        r = c / self.prev_close - 1
        if r == 0:
            return []
        d = 1 if r > 0 else -1
        dist = STRATEGIES["close_momentum"]["stop_mult"] * sum(self.last30) / len(self.last30) * c
        return [self._enter(d, c, c - d * dist)]


def build(stream):
    kind, market = stream.split(":")
    return {"noise_area": NoiseArea, "close_momentum": CloseMomentum}[kind](market)
