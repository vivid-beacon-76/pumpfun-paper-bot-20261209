# Strategy

## The market as the dev window shows it

1,222 curves were created in the 6-hour dev window; 1,123 traded, only 35
completed. A new curve's price typically pumps *inside a single slot* — by
the time a bot sees the batch, the price is already ~13% above the trade that
pushed real reserves over the buy-cap threshold — and then bleeds: from the
price a bot can actually buy at, the median curve is down 22–25% within 500
slots, and only a fat tail of moonshots ever comes back. Buying every curve
at the crossing and holding loses about 1.5–3.5 SOL on the window; the house
momentum baseline loses 9.6 SOL, mean reversion 3.9 SOL, the house sniper
0.49 SOL, equal-weight 0.019 SOL.

## Entry: mature momentum only

A curve becomes buyable only when **all** of these hold on the batch where
it traded:

- **Age ≥ 2,000 slots** since its CreateEvent. Fresh curves are mostly
  bundled launches that get dumped; waiting filters most of them out.
- **Net inflow ≥ 1 SOL** over the last 300 slots (buys minus sells).
- **≥ 5 distinct buyers** in that window, and the largest single buyer took
  **≤ 40%** of the buy volume — spread-out demand, not one wallet.
- **Price up 5–100%** over the window and **within 10% of the window high** —
  still rising, not already run away or rolling over.
- **Real quote reserves between 1 and 30 SOL**, and the 1%-of-real-reserve
  buy cap covers the full 0.05 SOL stake.

One stake per coin, never re-entered; at most 5 open positions (the
harness cap).

## Exits: tight, because the bleed is the base rate

A position is sold whole on the first trigger, measured on liquidation value
(sell proceeds after curve fees) against cost:

- **Take-profit +15%** — bank the spike before it reverses.
- **Stop loss −6%** — the median trade goes nowhere; cut it early.
- **Trailing stop −6% from the peak**, armed once the position is +3%.
- **Time limit 200 slots** after the fill — stale positions only bleed.

Sells already in flight are never re-issued (a rejected or failed sell frees
the exit guard so the position can be tried again).

## Why these numbers

Each choice was swept on a local replay simulator built from the kit's own
bonding-curve math and harness rules, then confirmed with the kit's
`grade-local` (process driver). The sweep moved from buy-everything
(−1.5 SOL) through filtered momentum (−0.47 SOL) to the shipped settings
(−0.007 SOL on the dev window, 45 round trips, 37.8% win rate, 0.44% max
drawdown, guardrails met). Tighter stops and shorter holds helped
monotonically until about −6%/200 slots; older-coin filters helped until
about 2,000–5,000 slots. Nothing in the sweep turned the dev window solidly
positive — the window itself is slightly negative-expectancy for every
configuration tried, including all four house baselines — so the shipped
settings are the closest-to-breakeven, lowest-drawdown point found, not an
overfit peak: neighbouring settings score within a few hundredths of a SOL.

## Determinism

No clock, no randomness, no I/O, no set iteration. All per-coin state lives
in insertion-ordered lists fed by the batch stream. `grade-local` replays
the entry twice and reports the action logs byte-identical.
