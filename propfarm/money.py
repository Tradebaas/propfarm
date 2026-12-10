"""Dollar economics of the live shadow accounts.

Every strategy runs a chain of accounts per firm and risk profile (a "slot"). A slot is judged on what a trader
would actually see: how often an evaluation is passed, what a funded account pays out, and what it all costs.

Small samples are shrunk toward the pooled result of all strategies on the same firm and profile, so a strategy
needs real evidence before it rises above the crowd.
"""
import numpy as np
import pandas as pd

from .config import LAB

DEAD = ("failed", "expired", "graduated", "stopped")
SLOT = ["sid", "firm", "profile"]


def slots(accounts):
    if not len(accounts):
        return pd.DataFrame(columns=SLOT + ["attempts", "resolved", "passed", "funded", "payouts", "paid", "fees", "pnl",
                                            "p_pass", "value", "cost", "ev", "net"])
    funded = accounts["funded_on"].notna()
    # a funded account only says something about payouts once it had time to earn one (five winning days at least)
    matured = funded & ((accounts["funded_days"].fillna(0) >= LAB["mature_days"]) | accounts["status"].isin(DEAD) | (accounts["paid"] > 0))
    a = accounts.assign(
        passed=accounts["passed_on"].notna(), funded=funded, matured=matured, paid_m=accounts["paid"].where(matured, 0.0),
        resolved=accounts["passed_on"].notna() | accounts["status"].isin(DEAD),
    )
    s = a.groupby(SLOT).agg(attempts=("attempt", "size"), resolved=("resolved", "sum"), passed=("passed", "sum"),
                            funded=("funded", "sum"), matured=("matured", "sum"), paid_m=("paid_m", "sum"), payouts=("payouts", "sum"),
                            paid=("paid", "sum"), fees=("fees", "sum"), pnl=("pnl", "sum")).reset_index()
    pool = s.groupby(["firm", "profile"])[["attempts", "resolved", "passed", "matured", "paid_m", "fees"]].sum()
    k, kv = LAB["shrink_attempts"], LAB["shrink_funded"]
    # open attempts count as not passed (yet): passes resolve faster than failures, so dividing by finished attempts
    # alone would overstate the pass rate early on
    p0 = ((pool["passed"] + 1) / (pool["attempts"] + 2)).rename("p0")
    # unknown (NaN) until enough funded accounts have matured: then ranking falls back to the pass rate
    v0 = (pool["paid_m"] / pool["matured"].where(pool["matured"] >= LAB["min_matured"])).rename("v0")
    c0 = (pool["fees"] / pool["attempts"]).rename("c0")
    s = s.join(pd.concat([p0, v0, c0], axis=1), on=["firm", "profile"])
    s["p_pass"] = (s["passed"] + k * s["p0"]) / (s["attempts"] + k)
    s["value"] = (s["paid_m"] + kv * s["v0"]) / (s["matured"] + kv)
    s["cost"] = (s["fees"] + k * s["c0"]) / (s["attempts"] + k)
    s["ev"] = s["p_pass"] * s["value"] - s["cost"]
    s["net"] = s["paid"] - s["fees"]
    # expected passes and their variance if this slot were as good as the pool: the basis of the pass lift
    s["exp"] = s["attempts"] * s["p0"]
    s["var"] = s["attempts"] * s["p0"] * (1 - s["p0"])
    return s.drop(columns=["p0", "v0", "c0", "paid_m"])


def per_strategy(sl, sids):
    """Best slot per strategy plus totals over all its slots."""
    cols = ["usd_ev", "usd_firm", "usd_profile", "usd_p_pass", "usd_value", "usd_cost", "usd_attempts", "usd_resolved",
            "usd_passed", "usd_funded", "usd_payouts", "usd_paid", "usd_fees", "usd_net", "usd_z_pass", "usd_ranked"]
    if not len(sl):
        out = pd.DataFrame(index=pd.Index(sids, name="sid"), columns=cols)
        out["usd_ranked"] = False
        return out
    best = sl.sort_values(["ev", "p_pass", "pnl"], ascending=False, na_position="last").drop_duplicates("sid").set_index("sid")
    tot = sl.groupby("sid")[["attempts", "resolved", "passed", "funded", "payouts", "paid", "fees", "net", "exp", "var"]].sum()
    tot["z_pass"] = (tot["passed"] - tot["exp"]) / np.sqrt(tot["var"].where(tot["var"] > 0))
    tot = tot.drop(columns=["exp", "var"])
    out = pd.DataFrame({
        "usd_ev": best["ev"], "usd_firm": best["firm"], "usd_profile": best["profile"], "usd_p_pass": best["p_pass"],
        "usd_value": best["value"], "usd_cost": best["cost"],
        **{f"usd_{c}": tot[c] for c in tot.columns},
    }).reindex(sids)
    out["usd_ranked"] = out["usd_resolved"].fillna(0) >= LAB["min_resolved"]
    out.index.name = "sid"
    return out


def pooled_pass(sl):
    if not len(sl):
        return None
    return float((sl["passed"].sum() + 1) / (sl["attempts"].sum() + 2))


def hopeless(board, p0):
    """Strategies that keep failing evaluations while peers pass: zero passes where the pooled pass rate makes that
    unlikely (below 5%)."""
    if p0 is None:
        return pd.Series(False, index=board.index)
    r = board["usd_resolved"].fillna(0)
    return (r >= LAB["usd_retire_resolved"]) & (board["usd_passed"].fillna(0) == 0) & ((1 - p0) ** r < 0.05)


def summary_rows(sl):
    """Pooled economics per firm and profile, for the dashboard."""
    if not len(sl):
        return {}
    out = {}
    for (firm, profile), g in sl.groupby(["firm", "profile"]):
        out.setdefault(firm, {})[profile] = {
            "resolved": int(g["resolved"].sum()), "passed": int(g["passed"].sum()), "funded": int(g["funded"].sum()),
            "attempts": int(g["attempts"].sum()),
            "pass_rate": float(g["passed"].sum() / g["attempts"].sum()),
            "matured": int(g["matured"].sum()),
            "paid_per_funded": float(g["paid"].sum() / g["matured"].sum()) if g["matured"].sum() else None,
            "cost_per_account": float(g["fees"].sum() / g["attempts"].sum()),
            "net_per_account": float((g["paid"].sum() - g["fees"].sum()) / g["attempts"].sum()),
        }
    return out


def early(board):
    """Early signal for the ranking while dollar evidence is thin: the pass lift over the pool (z-score), blended with
    the live R result per day. The R part is capped and damped for short histories; its weight fades as attempts finish."""
    r = board["usd_resolved"].fillna(0).to_numpy(float)
    w = r / (r + LAB["min_resolved"])
    # capped like the R part: with a tiny pooled pass rate early on, one lucky pass would otherwise dominate
    z = np.clip(np.nan_to_num(board["usd_z_pass"].to_numpy(float)), -3, 3)
    days = board["fwd_days"].fillna(0).to_numpy(float)
    t = np.clip(np.nan_to_num(board["fwd_t"].to_numpy(float)), -3, 3) * days / (days + LAB["early_days"])
    return w * z + (1 - w) * t
