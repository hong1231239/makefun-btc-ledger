# BTC Ledger — Trade 14 Assets, Keep the Most — make.fun entry

[![make.fun](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/hong1231239/makefun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/hong1231239/makefun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A Python 3.13 (stdlib only) trading bot for the BTC ledger competition.
It trades ETH, SOL and RAY against BTC, starting from 1 BTC, and tries to
maximise `final BTC × (1 − worst drawdown)` over the grading window.

## Strategy

Smoothed dual moving average with cross-asset confirmation:

- **Trend:** fast MA (4 candles, 1 h) vs slow MA (12 candles, 3 h) on close
  prices, in basis points, all integer arithmetic.
- **Buy:** trend > +95 bps, at least 2 of the 3 assets trending positive
  (breadth filter), and the latest single 15 m candle up no more than
  +80 bps (lag-1 anti-chase). Buys 20% of equity per asset.
- **Sell:** while holding, trend < −35 bps → sell 100%.
- **Execution:** orders fill at the next candle's open (t + 15 m). A pending
  order is settled only if the next candle's timestamp is exactly the
  expected one; a missed candle voids the order (per the rules).
- **Robustness:** malformed input lines are answered with `hold`, never a
  crash. Fully deterministic, no floats, no randomness, no network.

See [STRATEGY.md](STRATEGY.md) for the full rationale and numbers.

## Backtest (practice window, seed 20261205)

| Metric | This bot | Previous bot |
|---|---|---|
| Full window | **1.0267** | 1.0220 |
| Reversal window | **0.9872** | 0.9784 |
| Bootstrap p5 (40 windows) | **0.9762** | 0.9702 |
| Final BTC / worst drawdown / trades | 1.0385 / 1.14% / 7 | 1.0346 / 1.21% / 7 |

Kit momentum baseline: 0.6208.

## Files

- `main.py` — the bot (11,525 B, stdlib only)
- `STRATEGY.md` — strategy, rationale, and backtest numbers
- `LICENSE` — MIT

Built with Muse. Referral: [m1cjq5ww](https://make.fun/r/m1cjq5ww)
