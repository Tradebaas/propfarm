import os
from pathlib import Path

STORE = Path(os.environ.get("PROPFARM_STORE", Path(__file__).resolve().parent.parent / "store"))
BARS = Path(os.environ["PROPFARM_BARS"]) if os.environ.get("PROPFARM_BARS") else STORE

MARKETS = {
    "MES": {"yahoo": "ES=F", "pv": 5.0, "tick": 0.25, "micro": True, "open": "09:30", "close": "16:00"},
    "MNQ": {"yahoo": "NQ=F", "pv": 2.0, "tick": 0.25, "micro": True, "open": "09:30", "close": "16:00"},
    "MCL": {"yahoo": "CL=F", "pv": 100.0, "tick": 0.01, "micro": True, "open": "09:00", "close": "14:30"},
    "MGC": {"yahoo": "GC=F", "pv": 10.0, "tick": 0.10, "micro": True, "open": "08:20", "close": "13:30"},
    "ZN": {"yahoo": "ZN=F", "pv": 1000.0, "tick": 0.015625, "micro": False, "open": "08:20", "close": "15:00"},
    "M2K": {"yahoo": "RTY=F", "pv": 5.0, "tick": 0.1, "micro": True, "open": "09:30", "close": "16:00"},
    "MYM": {"yahoo": "YM=F", "pv": 0.5, "tick": 1.0, "micro": True, "open": "09:30", "close": "16:00"},
    "SIL": {"yahoo": "SI=F", "pv": 1000.0, "tick": 0.005, "micro": True, "ratio": 5, "open": "08:25", "close": "13:25"},
    "MHG": {"yahoo": "HG=F", "pv": 2500.0, "tick": 0.0005, "micro": True, "open": "08:10", "close": "13:00"},
    "ZB": {"yahoo": "ZB=F", "pv": 1000.0, "tick": 0.03125, "micro": False, "open": "08:20", "close": "15:00"},
    "M6E": {"yahoo": "6E=F", "pv": 12500.0, "tick": 0.0001, "micro": True, "open": "08:20", "close": "15:00"},
}

LIVE_MARKETS = ["MES", "MNQ", "MCL", "MGC", "ZN"]

STRATEGIES = {
    "noise_area": {
        "name": "Noise-area momentum",
        "source": "Zarattini, Aziz & Barbon (2024), Beat the Market, SSRN 4824172",
        "lookback": 14,
    },
    "close_momentum": {
        "name": "Market intraday momentum (last 30 min)",
        "source": "Gao, Han, Li & Zhou (2018) JFE; Baltussen, Da, Lammers & Martens (2021) JFE",
        "lookback": 20,
        "stop_mult": 2.0,
    },
}

STREAMS = [f"{s}:{m}" for s in STRATEGIES for m in LIVE_MARKETS]

SLIPPAGE_TICKS = 1
COMMISSION = {
    "topstep": {"MES": 1.22, "MNQ": 1.22, "M2K": 1.22, "MYM": 1.22, "MCL": 1.72, "MGC": 1.92, "SIL": 2.72, "MHG": 1.92,
                "ZN": 2.62, "ZB": 2.76, "M6E": 1.00},
    "apex": {"MES": 1.04, "MNQ": 1.04, "M2K": 1.04, "MYM": 1.04, "MCL": 1.34, "MGC": 1.34, "M6E": 0.82},
}
MINI_COMMISSION = {
    "topstep": {"MES": 3.78, "MNQ": 3.78, "M2K": 3.78, "MYM": 3.78, "MCL": 4.02, "MGC": 4.32, "SIL": 4.32, "MHG": 4.32, "M6E": 4.22},
    "apex": {"MES": 3.10, "MNQ": 3.10, "M2K": 3.10, "MYM": 3.10, "MCL": 3.34, "MGC": 3.54, "SIL": 3.54, "MHG": 3.54, "M6E": 3.54},
}

# Rules checked on 2026-12-10 against help.topstep.com (payout policy, consistency, XFA parameters) and the
# Apex 50K EOD rules (help center payout page plus a guide verified 2026-11-12). Apex evaluation price and any PA
# activation fee are not published outside checkout: $109 and $0 are assumptions.
FIRMS = {
    "topstep": {
        "eval_price": 49.0, "rebill_days": 30, "activation": 149.0,
        "target": 3000.0, "mll": 2000.0, "eval_lock": 0.0, "consistency": 0.55,
        "eval_max_minis": 5, "funded_split": 0.9, "payout_cap": 2000.0, "payout_frac": 0.5,
        "payout_min": 125.0, "win_day": 150.0, "win_days": 5,
        "scaling": [(1500.0, 2), (2000.0, 3), (float("inf"), 5)],
        "max_funded": 5,
    },
    "apex": {
        "eval_price": 109.0, "access_days": 30, "activation": 0.0,
        "target": 3000.0, "mll": 2000.0, "eval_lock": 1000.0, "lock": 100.0, "dll": 1000.0,
        "eval_max_minis": 6, "funded_split": 1.0,
        "funded_tiers": [(1500.0, 2, 1000.0), (3000.0, 3, 1000.0), (6000.0, 4, 2000.0), (float("inf"), 4, 3000.0)],
        "ladder": [1500.0, 1500.0, 2000.0, 2500.0, 2500.0, 3000.0],
        "payout_min": 500.0, "min_balance": 2600.0, "safety_net": 2100.0,
        "win_day": 250.0, "win_days": 5, "consistency": 0.5,
        "max_funded": 20,
    },
}

BANKROLL = {"start_cash": 2300.0, "weekly_budget_frac": 0.1, "max_stream_share": 0.3, "min_room": 150.0}

RISK_GRID = {"eval": [600.0, 1000.0, 1500.0, 2000.0], "funded": [300.0, 500.0, 800.0]}

LEARN = {"prior_trades": 20, "retire_after": 40, "retire_p": 0.15, "pass_prior": (3.0, 7.0)}

LAB = {
    "schema": 3, "history_days": 14, "fdr_q": 0.10,
    "per_family": 3, "max_corr": 0.7,
    "profiles": {"low": {"eval": 500.0, "funded": 250.0}, "mid": {"eval": 1000.0, "funded": 500.0}, "high": {"eval": 2000.0, "funded": 800.0}},
    "prove_days": 20, "prove_trades": 20, "retire_t": -1.5, "idle_days": 60, "max_turnover": 0.1,
    # dollar verdict: shrinkage toward the pooled firm/profile result, minimum finished attempts before a strategy is
    # ranked, and finished attempts without a single pass before it is retired
    "shrink_attempts": 4, "shrink_funded": 2, "min_resolved": 3, "usd_retire_resolved": 6, "mature_days": 14, "min_matured": 3, "early_days": 10,
}

# Combinations a trader could actually run: each week the picks are frozen from what the lab knew at that moment,
# then accounts are bought on them (up to the caps per firm, refilled the day after one closes) and played out on the
# live trades.
# - "keuze": does picking by the lab beat chance? "random" is the control group, with the same profile rule.
# - "regels": the same ten strategies as "top10" under different account rules, compared against "top10".
BASE_CAPS = {"topstep": 5, "apex": 10}
PLAYBOOKS = {
    "top3": {"label": "Top 3", "group": "keuze", "pick": "top", "n": 3, "caps": BASE_CAPS},
    "top10": {"label": "Top 10", "group": "keuze", "pick": "top", "n": 10, "caps": BASE_CAPS},
    "random": {"label": "Willekeurig (controle)", "group": "keuze", "pick": "random", "n": 10, "caps": BASE_CAPS},
    "top10_low": {"label": "Laag risico", "group": "regels", "pick": "top", "n": 10, "profile": "low", "caps": BASE_CAPS},
    "top10_high": {"label": "Hoog risico", "group": "regels", "pick": "top", "n": 10, "profile": "high", "caps": BASE_CAPS},
    "top10_apex": {"label": "Alleen Apex", "group": "regels", "pick": "top", "n": 10, "caps": {"apex": 15}},
    "top10_topstep": {"label": "Alleen Topstep", "group": "regels", "pick": "top", "n": 10, "caps": {"topstep": 15}},
    "top10_stop1": {"label": "Stoppen na eerste payout", "group": "regels", "pick": "top", "n": 10, "caps": BASE_CAPS, "stop_after_payouts": 1},
}
COMPARE = {"top3": "random", "top10": "random", "top10_low": "top10", "top10_high": "top10", "top10_apex": "top10",
           "top10_topstep": "top10", "top10_stop1": "top10"}

REGIMES = {"trend": (-0.5, 0.5), "ratio": (0.8, 1.25), "gap": (0.25, 1.0), "vix": (0.95, 1.05), "tod": (0.25, 0.75), "min_days": 20}

EXECUTOR = {
    "risk": 400.0,
    "remote": "https://github.com/Tradebaas/propfarm.git",
    # The dashboard/widget data is pushed to the repo's exec branch. The Mac's active GitHub account may
    # lack write access, so push with this account's gh token when it has one (set to "" to use plain git).
    "git_account": "Tradebaas",
    # Real Topstep 100K DLL Combine rules. Topstep enforces these itself; here they drive sizing, the
    # per-day loss stop and the dashboard. Account id stays out of git, in TOPSTEPX_ACCOUNT_ID.
    # day_target: evaluatie-dagstop. Zodra de gerealiseerde winst van vandaag >= dit bedrag is, plaatst de executor
    # geen nieuwe trades meer die dag (lopende trade loopt door op haar eigen bracket). Houdt de beste dag klein voor
    # de consistency-regel en legt de dagwinst vast. Zet op None/0 zodra het account funded is (dan maakt het niet meer uit).
    "rules": {"start": 100000.0, "target": 6000.0, "mll": 3000.0, "dll": 2000.0, "max_minis": 10, "consistency": 0.5, "day_target": 3000.0},
    # Up to five strategies analyse the market at once, but the executor keeps ONE position open at a time
    # (global flat-gate, see executor.step): a new entry is only placed when the whole account is flat.
    # Each strategy must be on its OWN market, so the single live position has exactly one owner.
    # Chosen 2026-12-21: robust (positive in both the 44-day backtest and the 8-day live-forward) and
    # timing-spread so they don't starve each other. Verified with a gated portfolio re-simulation.
    "strategies": [
        {"id": "orb:MES", "family": "orb", "market": "MES", "params": {"minutes": 30, "mode": "breakout", "target_r": 1, "half_stop": 1}},
        {"id": "orb:MGC", "family": "orb", "market": "MGC", "params": {"minutes": 30, "mode": "breakout", "target_r": 2, "half_stop": 0}},
        {"id": "orb:SIL", "family": "orb", "market": "SIL", "params": {"minutes": 15, "mode": "first_bar", "target_r": 2, "half_stop": 1}},
        {"id": "ema_cross:M2K", "family": "ema_cross", "market": "M2K", "params": {"fast": 10, "slow": 20, "stop_k": 1.0}},
        {"id": "bollinger:MNQ", "family": "bollinger", "market": "MNQ", "params": {"n": 20, "mode": "squeeze"}},
    ],
}
