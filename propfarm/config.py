MARKETS = {
    "MES": {"yahoo": "ES=F", "pv": 5.0, "tick": 0.25, "micro": True, "open": "09:30", "close": "16:00"},
    "MNQ": {"yahoo": "NQ=F", "pv": 2.0, "tick": 0.25, "micro": True, "open": "09:30", "close": "16:00"},
    "MCL": {"yahoo": "CL=F", "pv": 100.0, "tick": 0.01, "micro": True, "open": "09:00", "close": "14:30"},
    "MGC": {"yahoo": "GC=F", "pv": 10.0, "tick": 0.10, "micro": True, "open": "08:20", "close": "13:30"},
    "ZN": {"yahoo": "ZN=F", "pv": 1000.0, "tick": 0.015625, "micro": False, "open": "08:20", "close": "15:00"},
    "M2K": {"yahoo": "RTY=F", "pv": 5.0, "tick": 0.1, "micro": True, "open": "09:30", "close": "16:00"},
    "MYM": {"yahoo": "YM=F", "pv": 0.5, "tick": 1.0, "micro": True, "open": "09:30", "close": "16:00"},
    "SIL": {"yahoo": "SI=F", "pv": 1000.0, "tick": 0.005, "micro": True, "open": "08:25", "close": "13:25"},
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

COSTS = {"commission_rt_micro": 1.04, "commission_rt_mini": 4.00, "slippage_ticks": 1}

FIRMS = {
    "topstep": {
        "eval_price": 49.0, "rebill_days": 30, "activation": 149.0,
        "target": 3000.0, "mll": 2000.0, "eval_lock": 0.0, "consistency": 0.5,
        "eval_max_minis": 5, "funded_split": 0.9, "payout_cap": 5000.0, "payout_frac": 0.5,
        "payout_min": 125.0, "win_day": 150.0, "win_days": 5,
        "scaling": [(1500.0, 2), (2000.0, 3), (float("inf"), 5)],
        "max_funded": 5,
    },
    "apex": {
        "eval_price": 109.0, "access_days": 30, "activation": 0.0,
        "target": 3000.0, "mll": 2000.0, "lock": 100.0, "dll": 1000.0,
        "eval_max_minis": 6, "funded_max_minis": 3, "funded_split": 1.0,
        "ladder": [1500.0, 1500.0, 2000.0, 2500.0, 2500.0, 3000.0],
        "payout_min": 500.0, "min_balance": 2600.0, "safety_net": 2100.0,
        "win_day": 250.0, "win_days": 5, "consistency": 0.5,
        "max_funded": 20,
    },
}

BANKROLL = {"start_cash": 2300.0, "weekly_budget_frac": 0.1, "max_stream_share": 0.3, "min_room": 150.0}

RISK_GRID = {"eval": [600.0, 1000.0, 1500.0, 2000.0], "funded": [300.0, 500.0, 800.0]}

LEARN = {"prior_trades": 20, "retire_after": 40, "retire_p": 0.15, "pass_prior": (3.0, 7.0)}

LAB = {"risk": {"eval": 1000.0, "funded": 500.0}, "min_forward": 20, "fdr_q": 0.10, "history_days": 14}
