# propfarm

Dashboard: https://tradebaas.github.io/propfarm/ (add to the iPhone home screen via Share > Add to Home Screen).

Paper-trading farm that runs prop-firm accounts (Topstep 50K, Apex 50K EOD) on live market data with the firms' rules, and learns which strategy/market streams deserve new accounts.

- Runs hourly via `.github/workflows/propfarm.yml`, which also publishes `site/` plus the latest summaries to the `gh-pages` branch (Sun-Fri). Data: Yahoo Finance 5-minute futures bars (ES, NQ, CL, GC, ZN; micros priced off the same quotes).
- Strategies: noise-area momentum (Zarattini, Aziz & Barbon 2024) and last-30-minute market intraday momentum (Gao et al. 2018, Baltussen et al. 2021), each on five markets = ten streams.
- Learning loop: every stream is shadow-traded, net of costs, in R. A shrunk posterior decides which stream gets the next account (Thompson sampling), streams without evidence retire, and risk per trade is chosen by Monte Carlo on each stream's own R distribution against the firm's rules.
- Output: `propfarm/out/live/summary.json` (dashboard data), `propfarm/out/live/state.json`, `propfarm/out/live/trades.jsonl`; `propfarm/out/replay/` replays stored history with the same code.

Local: `python -m propfarm.run live` or `python -m propfarm.run replay`; tests: `python -m pytest propfarm/tests`.
