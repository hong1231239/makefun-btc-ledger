# Strategy

## The bot

A smoothed dual moving-average trend follower on ETH, SOL and RAY, each
quoted in BTC. For each asset it keeps the last 12 closes (3 hours) and,
on every candle line, computes the trend in integer basis points:

- **Trend** = (4-candle average / 12-candle average − 1) × 10000.
  Averaging both ends of the window instead of comparing two single
  closes removes the endpoint noise that the 15-minute lag-1 mean
  reversion feeds on.
- **BUY 20%** of total holdings when the trend exceeds **+95 bps**, at
  least **2 of the 3 assets** are trending up (breadth: a lone asset
  spiking while the others sit still is usually a false breakout), and
  the latest single 15-minute candle rose no more than **+80 bps**
  (anti-chase: do not buy into the top of a one-candle pulse that is
  likely to revert). Only when the bot holds none of that asset.
- **SELL 100%** when the trend falls below **−35 bps** while holding.
  Entry is strict, exit is quick: the score punishes drawdown linearly,
  so giving back less of a move is worth as much as catching more of it.
- **HOLD** otherwise.

No other signal is used. No floats, no randomness, no time or network
use: the same input always gives the same output.

## Why this shape

Backtested on the practice window (2026-12-01 to 2026-12-04, 288 steps)
with an exact-integer replay of the rules (fills at next open, 0.3% fee,
score = final BTC × (1 − worst drawdown)):

| bot | practice score | final BTC | worst DD | trades |
|---|---|---|---|---|
| hold | 1.0000 | 1.0000 | 0.00% | 0 |
| kit momentum baseline | 0.6208 | 0.7879 | 21.21% | 440 |
| buy-and-hold (33% each) | 1.0544 | 1.0809 | 2.45% | 3 |
| previous bot (16-candle return, ±2%) | 1.0220 | 1.0346 | 1.21% | 7 |
| **this bot** | **1.0267** | **1.0385** | **1.14%** | **7** |

The kit momentum baseline (buy on any up candle, sell on any down candle)
loses badly: 15-minute returns are noisy and slightly mean-reverting at
lag 1, so single-candle momentum is whipsaw plus fees. The previous bot
(16-candle single-point return, buy 20% above +2%, sell 100% below −2%)
fixed the whipsaw but still paid endpoint noise: a return computed from
two single closes can be high only because the last close happens to be
a pulse, and the next candle reverts it.

This version is better on all three acceptance bars at once, not just
the headline number:

| window | previous bot | this bot |
|---|---|---|
| practice (full) | 1.0220 | **1.0267** |
| first half | 0.9891 | 0.9966 |
| second half | 1.0272 | 1.0262 |
| time-reversed | 0.9784 | **0.9872** |
| bootstrap mean (40 windows) | 1.0130 | 1.0076 |
| bootstrap p5 | 0.9702 | **0.9762** |
| bootstrap min | 0.9628 | 0.9585 |

The three bars were: full > 1.0220, reversed ≥ 0.9784, bootstrap
p5 ≥ 0.97. An earlier candidate with a 4/16 average and a 25% buy size
passed the first two but failed the tail bar (p5 0.9584) — it traded
point gains for tail risk. The winning combination is the (4, 12)
average with a 20% buy size and an earlier entry (+95 bps instead of
+110): the entry threshold, not the size, is what closes the gap.
Ablations on the same windows: breadth 2 beats breadth 1 on the
reversed window by +0.0214; the lag-1 filter is nearly neutral (it
rarely binds); a (3, 12) average looks best on the full window but
makes zero trades on the reversed window, which would be
prize-ineligible; 30% buys give the best full-window score but the
worst p5.

Buy-and-hold scores higher on the practice window only because the
alts happened to drift up against BTC there. On a time-reversed copy of
the window (same candles, drift down instead of up) buy-and-hold scores
0.82 while this bot scores 0.99 — it adapts instead of betting on the
drift direction. The final window is future data and nothing here was
fitted to it.

## Bookkeeping

The bot mirrors the replay's accounting so its decisions use the same
state the replay will use. An order decided on bar t fills at the next
candle's open (t + 900,000 ms); the bot records that expected fill time
with the order and settles it only when the asset's next line closes
exactly at that time. A later line means a candle was missed, so the
order never filled and is discarded — a targeted test confirms both a
skipped buy and a skipped sell are correctly not filled, while a
normal next candle still fills. On every new line the bot also drops any
other asset's order whose expected time has passed, releasing the
reserved funds. A gapped-window replay shows zero additional ledger
desync from gaps (the residual −0.000106 BTC is the usual one-step
stale-close modelling error, which the scoring replay does not share).

Balance and position quantities are updated with the same integer fill
math as the rules, and a buy is only sent when its spend fits the
balance less pending buys (with a 1% safety margin, because the bot's
estimate of total holdings lags the replay's by one candle for assets
not yet seen this step). A malformed input line is answered with a hold
so the bot never breaks lockstep.
