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

## Dollar verdict

Strategies are ranked on what one account would earn, not on R per trade: pass rate × payout per funded account − account costs, at the best firm and risk profile for that strategy. Small samples are shrunk toward the pooled result of all strategies on the same firm and profile; open attempts count as not passed yet. Payout value stays unknown until at least three funded accounts in a pool had 14 days to earn one; until then the ranking uses the pass rate. A strategy counts as ranked after three finished attempts.

Weekly evolution retires strategies that finished six or more attempts without a single pass while the pooled pass rate makes that unlikely (below 5%), plus the R-based rule below. New variants are mutations of strategies that pass evaluations and get paid.

## Playbooks

A trader's view on top of the lab (`PLAYBOOKS` in `config.py`). Each week the picks are frozen from what the lab knew at that moment (a pick may only be redone while no session has been played on it). Accounts are bought on the picks up to the playbook's caps, replaced the day after one closes, and played out on the live trades with the full firm rules, including Topstep's limit of five funded accounts.

- Strategy choice: top 3 and top 10 of the ranking against a random control set with the same profile rule (5 Topstep, 10 Apex).
- Account rules, all on the same ten strategies as top 10: low risk, high risk, only Apex (15), only Topstep (15), stop an account after its first payout.

"Leert hij?" on the dashboard compares each playbook with its baseline (top 3 and top 10 against random, rule variants against top 10): pass rate over distinct account paths (identical copies bought the same day count once) and net result per week, each with a 95% band. Pass rates are only judged once both sides have at least ten distinct accounts, at least half of them finished; money needs at least three common weeks.

## Early signal

Until a strategy has finished three attempts and payout values are known, the ranking leans on an early score: the pass lift over the pool (z-score, capped at 3) blended with the live R t-stat per day (capped at 3 and damped for short histories). The weight moves from R to passes as attempts finish.

## Firm rules

Checked on 2026-12-10: Topstep 50K consistency 55% (best day / total profit), XFA payout 50% of balance capped at $2,000 (standard path), 5 winning days of $150. Apex 50K EOD: evaluation drawdown trails until the target balance (floor stops at +$1,000), funded drawdown locks at +$100, funded size and daily loss limit scale with profit (2/3/4 minis; $1,000/$1,000/$2,000/$3,000). The Apex evaluation price ($109) and PA activation fee ($0) are assumptions: Apex publishes them only at checkout.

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
| `lab/leaderboard.parquet` | per strategy: Sharpe, drawdown, win rate, frequency, R per trade, profit factor, stake and profit per trade, prop results, dollar verdict (`usd_*`), rank |
| `lab/regimes.parquet` | results per family per market condition |

Query with DuckDB, for example `select * from 'lab/trades/*.parquet' t join 'lab/strategies.parquet' s using (sid) join 'lab/context.parquet' c on c.market = s.market and c.day = t.day`.

## Local

`PROPFARM_STORE=<checkout of data branch> python -m propfarm.lab`; tests: `python -m pytest propfarm/tests`.

## Echte uitvoering (Topstep, op een Mac)

`propfarm/executor.py` draait tot vijf strategieën tegelijk op je echte Topstep-account, met dezelfde signaalcode als
het lab, maar met **één positie tegelijk**: een nieuwe entry komt er alleen als het hele account plat is (globale
flat-gate, `Executor.account_flat`), zodat er altijd maar één entry/stop/target open staat. Zo lopen meer trades per
dag zonder dat het risico stapelt. Elke strategie zit op een eigen markt, zodat de ene live positie precies één
eigenaar heeft. De set (zie `EXECUTOR.strategies`) is gekozen op robuustheid (positief in zowel de 44-daagse backtest
als de live-terugblik) en op gespreide sessietijden, en geverifieerd met een gegate portfolio-hersimulatie. Het
hergebruikt de BYOS headless-login (`propfarm/headless_auth.py`, zelfde TopstepX-login), dus geen officiële API-key.
REST-only, geen realtime hub, zodat de naked-zone-bot niet wordt geraakt. Orders komen alleen van de Mac zelf
(Topstep-regel).

Account en regels staan in `propfarm/config.py` onder `EXECUTOR` (nu een 100K DLL Combine: doel $6.000, trailing max
loss $3.000, daglimiet $2.000, cap 10 mini's, 50% consistentie). Inzet $400 per trade, elke trade met een stop-bracket,
en twee dag-stops die geen nieuwe trades meer plaatsen: vóór de daglimiet (verlies) en, in de evaluatiefase, zodra de
dagwinst de `day_target` ($3.000) raakt. Zet `day_target` op None zodra het account funded is. Het account-ID staat niet in git maar lokaal in
`~/.propfarm/topstepx.env` (`TOPSTEPX_ACCOUNT_ID`).

- Activeren: `./executor.sh install` (venv + Playwright-chromium, vraagt login en het account-ID, zet een launchd-dienst).
  Stoppen: `./executor.sh stop` (`~/.propfarm/STOP`; open posities gaan binnen 5 min dicht, daarna geen nieuwe trades).
- Elke 5 minuten plaatst/sluit het market-orders met bracket precies waar het lab dat doet, en publiceert
  `~/.propfarm/exec/summary.json` naar de `exec`-branch: per trade de echte fill naast de simulatie, plus de
  Combine-stand. Het dashboard toont dit op de **Echt**-tab en als strook bovenaan Overzicht.
- Vereist: het account op **Auto OCO Brackets** (TopstepX > Settings > Risk Settings), anders weigert de API de bracket
  (errorCode 2). Niet het account van de naked-zone-bot gebruiken.
