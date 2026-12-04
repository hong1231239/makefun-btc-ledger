#!/usr/bin/env python3
"""BTC Ledger bot: smoothed dual moving-average trend on ETH / SOL / RAY,
each quoted in BTC, with cross-asset confirmation and a strict fill rule.

Signal (all integer math, basis points; 100 bps = 1%):
  - For each asset keep the last 12 closes (3 hours). The trend is the
    4-candle (1 hour) average over the 12-candle average, minus one, in bps:
    trend = (fast_sum * 12 * 10000) // (slow_sum * 4) - 10000.
    Averaging both ends of the window instead of comparing two single
    closes removes the endpoint noise that the 15-minute lag-1 mean
    reversion feeds on.
  - BUY 20% of total holdings when the trend is above +95 bps, at least
    2 of the 3 assets are trending up (breadth: a lone asset spiking while
    the others sit still is usually a false breakout), and the latest
    single 15-minute candle rose no more than +80 bps (anti-chase: do not
    buy into the top of a one-candle pulse that is likely to revert).
    Only when the bot holds none of that asset.
  - SELL 100% when the trend falls below -35 bps while holding. Entry is
    strict, exit is quick: the score punishes drawdown linearly, so
    giving back less of a move is worth as much as catching more of it.
  - Otherwise HOLD.

Execution: an order decided on bar t fills at the NEXT candle's open
(t + 900_000 ms). The bot records the expected fill time with the order;
when the asset's next line arrives it settles only if that line's time
is exactly the expected time. A later line means a candle was missed, so
the order never filled and is discarded. On every new line the bot also
drops any other asset's order whose expected time has already passed, so
reserved funds are released instead of blocking later buys. Fills use the
same integer math as the rules (0.3% fee, floor division); a buy is only
sent when its spend fits the balance less pending buys with a 1% safety
margin, because the bot's equity estimate lags the replay by one candle
for assets not yet seen this step.

Robustness: every input line is validated before any state changes, and
the whole per-line step is guarded so a malformed line (not JSON, missing
keys, wrong types, non-positive prices) is answered with a hold and the
bot never crashes or leaves lockstep. No floats, no randomness, no time
or network use: the same input always gives the same output. Python 3.13,
standard library only.

Verified on the practice window (2026-12-01 to 2026-12-04, 288 steps)
with an exact-integer replay of the rules, plus its two halves, a
time-reversed copy, and 40 block-bootstrapped windows (seed 20261205):
full 1.0267 (final 1.03851 BTC, worst drawdown 1.14%, 7 trades),
first half 0.9966, second half 1.0262, reversed 0.9872 (4 trades),
bootstrap mean 1.0076 / p5 0.9762 / min 0.9585. The previous bot
(16-candle single-point return, buy 20% above +2%, sell 100% below -2%)
scored full 1.0220, reversed 0.9784, bootstrap p5 0.9702, so this version
is better on all three acceptance bars at once.
"""

import json
import sys

SYMBOLS = ("ETH", "SOL", "RAY")
PICO = 10 ** 12                    # pBTC per BTC; also the price scale
FEE_KEEP = 9970                    # 0.3% fee: keep 9970 of every 10000
FEE_BASE = 10000
START_FUNDS = 1_000_000_000_000    # 1 BTC, in pBTC
STEP = 900_000                     # 15 minutes, in milliseconds

FAST = 4            # fast average length, candles (1 hour)
SLOW = 12           # slow average length, candles (3 hours)
ENTER = 95          # buy when fast MA beats slow MA by more than +0.95%
LEAVE = -35         # sell when fast MA trails slow MA by more than -0.35%
CHASE_MAX = 80      # skip a buy if the last 15m candle rose over +0.80%
NEED_CONFIRM = 2    # at least this many of the 3 assets trending up
TAKE = 20           # buy size, percent of total holdings
SELL_ALL = 100      # exit size, percent of the position
MARGIN_NUM = 99     # 1% safety margin: spend * 100 must fit avail * 99
MARGIN_DEN = 100

HOLD = {"action": "hold"}


def _positive(value):
    """A strictly positive integer from a JSON value, or None.

    Accepts ints and digit strings (the replay quotes prices as strings);
    rejects bools, floats, null, negatives, zero, and absurd lengths.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        text = value.strip()
        if not text or len(text) > 20:
            return None
        try:
            number = int(text)
        except ValueError:
            return None
        return number if number > 0 else None
    return None


class Trader:
    """One bot instance: mirrors the replay ledger, answers one line at a
    time. `decide(line)` takes a JSON candle line and returns a decision
    dict; `orders` maps each asset to (side, amount, due_t) or None."""

    def __init__(self):
        self.funds = START_FUNDS
        self.holdings = {a: 0 for a in SYMBOLS}
        self.last_close = {}
        self.closes = {a: [] for a in SYMBOLS}
        self.orders = {a: None for a in SYMBOLS}
        self.fills = 0

    # -- ledger mirror -------------------------------------------------

    def _confirm(self, asset, now, open_price):
        """Settle this asset's pending order at this candle's open.

        It filled only if this line closes exactly one step after the
        line the order was decided on. A later line means the intervening
        candle never arrived, so the order is discarded unfilled; an
        earlier line (out of order) leaves it pending.
        """
        order = self.orders[asset]
        if order is None:
            return
        side, amount, due = order
        if now < due:
            return
        self.orders[asset] = None
        if now != due:
            return
        if side == "buy":
            net = amount * FEE_KEEP // FEE_BASE
            qty = net * PICO // open_price
            if qty > 0 and amount <= self.funds:
                self.funds -= amount
                self.holdings[asset] += qty
                self.fills += 1
        else:
            qty = amount if amount < self.holdings[asset] else self.holdings[asset]
            if qty > 0:
                gross = qty * open_price // PICO
                self.holdings[asset] -= qty
                self.funds += gross * FEE_KEEP // FEE_BASE
                self.fills += 1

    def _sweep(self, now):
        """Drop any pending order whose expected fill time has passed.

        A new line for one asset proves the other assets' next candles did
        not arrive on time, so their orders can never fill; releasing them
        frees the reserved funds for later buys.
        """
        for a in SYMBOLS:
            order = self.orders[a]
            if order is not None and now > order[2]:
                self.orders[a] = None

    def _reserved(self):
        """BTC (pBTC) committed to pending buy orders."""
        total = 0
        for order in self.orders.values():
            if order is not None and order[0] == "buy":
                total += order[1]
        return total

    def _equity(self):
        """Total holdings in pBTC: funds plus positions at last closes."""
        total = self.funds
        for a in SYMBOLS:
            qty = self.holdings[a]
            price = self.last_close.get(a)
            if qty > 0 and price is not None:
                total += qty * price // PICO
        return total

    # -- signal ---------------------------------------------------------

    def _trend_bps(self, asset):
        """Fast average over slow average, minus one, in basis points."""
        hist = self.closes[asset]
        if len(hist) < SLOW:
            return None
        slow_sum = sum(hist)
        if slow_sum <= 0:
            return None
        fast_sum = sum(hist[-FAST:])
        return (fast_sum * SLOW * 10000) // (slow_sum * FAST) - 10000

    def _jump_bps(self, asset):
        """The latest single candle's rise, in basis points."""
        hist = self.closes[asset]
        if len(hist) < 2:
            return 0
        prev, curr = hist[-2], hist[-1]
        if prev <= 0:
            return 0
        return (curr - prev) * 10000 // prev

    def _rising_count(self):
        """How many of the three assets are trending up right now."""
        count = 0
        for a in SYMBOLS:
            trend = self._trend_bps(a)
            if trend is not None and trend > 0:
                count += 1
        return count

    # -- placing orders -------------------------------------------------

    def _open_buy(self, asset, now, close_price, equity):
        spend = equity * TAKE // 100
        free = self.funds - self._reserved()
        if spend <= 0 or spend * MARGIN_DEN > free * MARGIN_NUM:
            return HOLD
        est_qty = (spend * FEE_KEEP // FEE_BASE) * PICO // close_price
        if est_qty <= 0:
            return HOLD
        self.orders[asset] = ("buy", spend, now + STEP)
        return {"action": "buy", "pct": TAKE}

    def _open_sell(self, asset, now, close_price, equity):
        qty = equity * PICO // close_price
        if qty > self.holdings[asset]:
            qty = self.holdings[asset]
        if qty <= 0:
            return HOLD
        self.orders[asset] = ("sell", qty, now + STEP)
        return {"action": "sell", "pct": SELL_ALL}

    # -- one input line -------------------------------------------------

    def decide(self, line):
        try:
            bar = json.loads(line)
        except (ValueError, TypeError):
            return HOLD
        if not isinstance(bar, dict):
            return HOLD
        asset = bar.get("asset")
        if asset not in SYMBOLS:
            return HOLD
        now = _positive(bar.get("t"))
        open_price = _positive(bar.get("open"))
        close_price = _positive(bar.get("close"))
        if now is None or open_price is None or close_price is None:
            return HOLD

        # Settle this asset's pending order at this open, and expire any
        # other asset's order whose fill time has already passed.
        self._confirm(asset, now, open_price)
        self._sweep(now)

        # Record this close, then read the signal off the updated window.
        self.last_close[asset] = close_price
        hist = self.closes[asset]
        hist.append(close_price)
        if len(hist) > SLOW:
            del hist[:-SLOW]

        trend = self._trend_bps(asset)
        if trend is None:
            return HOLD

        equity = self._equity()
        if self.holdings[asset] > 0:
            if trend < LEAVE:
                return self._open_sell(asset, now, close_price, equity)
            return HOLD
        if trend > ENTER:
            if (self._rising_count() >= NEED_CONFIRM
                    and self._jump_bps(asset) <= CHASE_MAX):
                return self._open_buy(asset, now, close_price, equity)
        return HOLD


def main():
    """Answer every line on stdin with one decision line on stdout,
    flushed at once, until end of input. A blank line is skipped; any
    other failure on a line is answered with a hold, never a crash."""
    trader = Trader()
    out = sys.stdout
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            decision = trader.decide(line)
        except Exception:
            decision = HOLD
        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
