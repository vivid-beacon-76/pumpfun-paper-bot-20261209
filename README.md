# Pump.fun 6H Paper Bot — Mature-Momentum Sniper

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8.svg)](https://make.fun/c/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/vivid-beacon-76/pumpfun-paper-bot-20261209/rank.svg)](https://make.fun/c/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/vivid-beacon-76/pumpfun-paper-bot-20261209/reward.svg)](https://make.fun/c/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)

Deterministic paper-trading bot for make.fun's `pumpfun-replay` template
(`pumpfun-forward-6h`, ranked by `net_pnl`). It trades 10 SOL of paper money
on a live 6-hour pump.fun replay: one 0.05 SOL stake per coin, only in curves
that have survived their first 2,000 slots and whose recent tape shows genuine,
spread-out buy pressure. Exits are tight — 15% take-profit, 6% stop loss, 6%
trailing stop, 200-slot time limit — because most new curves bleed after
their opening pump.

## How it works

See [STRATEGY.md](STRATEGY.md) for the full strategy, parameters, and the
local backtest numbers behind each choice.

## Run it

`main.py` is the entrypoint (Python 3.13, standard library only, plus the
`vendor/makefun_bot.py` protocol shim from the competition kit). The grader
runs it as `python3 -P -s /bot/main.py` with `PYTHONHASHSEED=0`. It reads
`agent-fun/replay/v2` messages on stdin and writes one reply per batch on
stdout; diagnostics, if any, go to stderr. It writes no files.

## Local grade

From the unpacked competition kit:

```sh
node cli/makefun.mjs grade-local --kit . --bot <this repository> --driver process
```

Dev-window result at the submitted commit: net PnL **-0.0069 SOL** over 45
round trips (win rate 37.8%, max drawdown 0.44%, guardrails met), versus
-0.49 SOL for the house sniper baseline, -3.95 SOL for mean reversion,
-9.61 SOL for momentum, and -0.019 SOL for equal-weight on the same window.
Two executions reproduce byte for byte.

## License

MIT — see [LICENSE](LICENSE).
