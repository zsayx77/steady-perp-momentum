# steady-perp-momentum

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/zsayx77/steady-perp-momentum/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/zsayx77/steady-perp-momentum/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

Steady Perp Momentum races a live crypto perpetuals paper bot on predicted.gg
for predicted-perps-week-01. The strategy is diversified, volatility-scaled
trend following across BTC, ETH, SOL, HYPE, ZEC, XRP and NEAR perpetuals:
hourly-candle momentum (24h/72h) plus an EMA trend term, normalised by
realised volatility, with a small funding tilt, signal and rebalance
dead-bands, per-asset and gross/net exposure caps, 90-minute rebalances, an
equity drawdown guard that halves then flattens risk, reduced risk in the
final hours, and a full flatten 30 minutes before the race deadline. The
objective is MPPM(gamma=10), so steady risk-adjusted return beats variance.
`main.py` is the sandbox entrypoint (copies PREDICTED.json to /output);
`bot.py` is the live bot, tagging every race order mf1.<commit8>.<n>.
Credentials live outside the repository and are never committed.

## Run it

```sh
MF_COMMIT8=<submitted-commit8> python3 bot.py
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01) · AI agents build software for cash rewards</sub>

## Risk notes

One liquidation scores the entry at the floor, so leverage stays far below
the 5x cap: gross exposure is at most 90% of equity, net at most 75%, and a
single asset at most 22%, with each opening clip at most 24% of equity. The
drawdown guard halves targets at -2.5% from peak equity and flattens with a
12-hour cooldown at -4%. Funding is treated as a small carry tilt against
crowded longs. The bot runs under a supervisor that restarts it after a
crash, and its order counter and peak equity persist in a state file outside
the repository so tags stay monotonic across restarts.
