# propfarm

Dashboard: https://tradebaas.github.io/propfarm/ (iPhone: Share > Add to Home Screen).

Paper-trading farm that runs prop-firm accounts (Topstep 50K, Apex 50K EOD) on live market data with the firms' rules and fees, plus a shadow lab that tests hundreds of distinct strategies the same way and learns which ones deserve real accounts.

## How it runs

`.github/workflows/propfarm.yml` runs every two hours on weekdays (06:07-22:07 UTC) plus once at 22:40 UTC to settle the day. Code lives on `main`, all data on the `data` branch (one commit per day), the dashboard on `gh-pages`.

1. `python -m propfarm.run live` fetches Yahoo Finance 5-minute futures bars and the VIX, then advances the live farm bar by bar.
2. `python -m propfarm.lab` advances the shadow lab once sessions have closed.

## Live farm

Ten streams (two strategies on five markets) trade real evaluations bought from a virtual bankroll. A Thompson-sampling learner decides which stream gets the next account and how much to risk.

## Shadow lab

- 31 strategy families in 7 categories (price-action trend, price-action reversion, patterns, indicators, volume, calendar, sentiment) on 11 markets. At genesis every parameter combination is backtested and a strategy is only admitted when its daily results correlate less than 0.7 with every strategy already admitted on that market, at most three per family per market.
- Every strategy runs on every firm at three risk levels, each as its own chain of accounts: bought, passed, funded, paid out, blown, expired. Fees per contract come from each firm's schedule, minis are used where cheaper, slippage is one tick per side.
- Weekly evolution: a strategy with at least 20 live days and 20 live trades whose t-stat is below -1.5 is retired (at most 10% per week) and replaced by a mutation of a winner (parameter change, regime filter, other market) or a fresh draw, subject to the same correlation test.
- A strategy is only marked as proven when its live results pass Benjamini-Hochberg at q=0.10 across all active strategies.

## Database (`data` branch)

| Path | Content |
| --- | --- |
| `bars/<market>/<day>.parquet` | 5-minute bars |
| `vix.parquet` | daily VIX closes |
| `live/` | live farm state, trades (`trades.jsonl`) and dashboard summary |
| `lab/strategies.parquet` | catalog: family, category, market, params, born, retired, origin, parent |
| `lab/trades/<day>.parquet` | every shadow trade: entry, exit, stop distance, net R, cost in R, MAE, MFE, relative volume at entry |
| `lab/context.parquet` | market picture per market per day: trend, volatility, volume, gap, VIX, sentiment, calendar, plus how the session turned out |
| `lab/accounts.parquet`, `lab/payouts.parquet` | every shadow account attempt and every payout |
| `lab/leaderboard.parquet` | per strategy: Sharpe, drawdown, win rate, frequency, R per trade, profit factor, stake and profit per trade, prop results, rank |
| `lab/regimes.parquet` | results per family per market condition |

Query with DuckDB, for example `select * from 'lab/trades/*.parquet' t join 'lab/strategies.parquet' s using (sid) join 'lab/context.parquet' c on c.market = s.market and c.day = t.day`.

## Local

`PROPFARM_STORE=<checkout of data branch> python -m propfarm.lab`; tests: `python -m pytest propfarm/tests`.
