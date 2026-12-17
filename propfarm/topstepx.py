import time
from datetime import datetime, timezone

try:
    from curl_cffi import requests as _http

    def _session():
        return _http.Session(impersonate="chrome120")
except ImportError:
    import requests as _http

    def _session():
        return _http.Session()

API = "https://api.topstepx.com/api"
TOKEN_TTL = 20 * 3600
WORKING = (1, 6)
LONG, SHORT = 1, 2


class TopstepXError(RuntimeError):
    pass


class Client:
    """REST-only TopstepX/ProjectX client. The JWT comes from token_provider (the BYOS headless login),
    so no official API key is used. It never opens a realtime hub, so it won't disturb the naked-zone-bot."""

    def __init__(self, token_provider):
        self.token_provider = token_provider
        self.token, self.issued = None, 0.0
        self.http = _session()

    def _call(self, path, body, retry=True):
        if self.token is None or time.time() - self.issued > TOKEN_TTL:
            self.token, self.issued = self.token_provider(), time.time()
        r = self.http.post(f"{API}/{path}", json=body, timeout=30,
                           headers={"Authorization": f"Bearer {self.token}", "accept": "text/plain"})
        if r.status_code == 401 and retry:
            self.token = None
            return self._call(path, body, retry=False)
        r.raise_for_status()
        data = r.json()
        if data.get("success") is False:
            raise TopstepXError(f"{path}: {data.get('errorCode')} {data.get('errorMessage')}")
        return data

    def accounts(self):
        return self._call("Account/search", {"onlyActiveAccounts": True})["accounts"]

    def contract(self, symbol):
        found = self._call("Contract/search", {"live": False, "searchText": symbol})["contracts"]
        active = [c for c in found if c.get("activeContract") and str(c.get("name", "")).startswith(symbol)]
        exact = [c for c in active if str(c.get("symbolId", "")).endswith("." + symbol)]
        pick = (exact or active or [None])[0]
        if pick is None:
            raise TopstepXError(f"no active contract for {symbol}")
        return pick

    def bars(self, contract_id, start, end):
        body = {"contractId": contract_id, "live": False, "startTime": iso(start), "endTime": iso(end),
                "unit": 2, "unitNumber": 5, "limit": 20000, "includePartialBar": False}
        return self._call("History/retrieveBars", body)["bars"]

    def positions(self, account_id):
        return self._call("Position/searchOpen", {"accountId": account_id})["positions"]

    def open_orders(self, account_id):
        return self._call("Order/searchOpen", {"accountId": account_id})["orders"]

    def place(self, account_id, contract_id, side, size, sl_ticks, tp_ticks=None):
        body = {"accountId": account_id, "contractId": contract_id, "type": 2, "side": side, "size": size,
                "stopLossBracket": {"ticks": sl_ticks, "type": 4}}
        if tp_ticks:
            body["takeProfitBracket"] = {"ticks": tp_ticks, "type": 1}
        return self._call("Order/place", body)["orderId"]

    def cancel(self, account_id, order_id):
        self._call("Order/cancel", {"accountId": account_id, "orderId": order_id})

    def close(self, account_id, contract_id):
        self._call("Position/closeContract", {"accountId": account_id, "contractId": contract_id})
        for o in self.open_orders(account_id):
            if o.get("contractId") == contract_id and o.get("status") in WORKING:
                self.cancel(account_id, o["id"])

    def trades(self, account_id, start):
        found = self._call("Trade/search", {"accountId": account_id, "startTimestamp": iso(start)})["trades"]
        return sorted((t for t in found if not t.get("voided")), key=lambda t: (t["creationTimestamp"], t["id"]))


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def roundtrips(fills):
    out, lots = [], {}
    for f in fills:
        cid, size, price = f["contractId"], int(f["size"]), float(f["price"])
        cost = float(f.get("fees") or 0) + float(f.get("commissions") or 0)
        if f.get("profitAndLoss") is None:
            lots.setdefault(cid, []).append([f["creationTimestamp"], price, size, int(f["side"]), cost])
            continue
        need, legs, q = size, [], lots.get(cid, [])
        while need and q:
            take = min(need, q[0][2])
            legs.append((q[0][0], q[0][1], take, q[0][3], q[0][4] * take / max(q[0][2], 1)))
            q[0][4] -= legs[-1][4]
            q[0][2] -= take
            need -= take
            if not q[0][2]:
                q.pop(0)
        if not legs:
            continue
        n = sum(x[2] for x in legs)
        out.append({"contract": cid, "opened": legs[0][0], "closed": f["creationTimestamp"], "dir": 1 if legs[0][3] == 0 else -1,
                    "size": n, "entry": sum(x[1] * x[2] for x in legs) / n, "exit": price,
                    "gross": float(f["profitAndLoss"]), "fees": round(cost + sum(x[4] for x in legs), 2)})
    return out
