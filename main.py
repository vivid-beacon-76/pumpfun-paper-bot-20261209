"""Pump.fun 6h paper bot: mature-momentum entries with tight exits.

Every new bonding curve is watched from its CreateEvent. A curve earns a buy
only once it is old enough to have shaken out bundled launches (2,000 slots)
and its recent tape shows genuine, spread-out demand: at least 1 SOL of net
inflow over the last 300 slots, five or more distinct buyers, no single buyer
taking over 40% of the buy volume, and the price up but not run away, sitting
within 10% of its window high. One 0.05 SOL stake per coin, never re-entered.

A position is sold whole on the first of: a 15% take-profit, a 6% stop loss
against cost, a 6% trailing stop once the position is 3% in profit, or 200
slots after the fill. Sells already in flight are never re-issued.

Deterministic by construction: no clock, no randomness, no I/O; every loop
follows batch order or insertion order, never a set.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

SIGNAL_WINDOW = 300
MIN_NET_INFLOW = SOL
MIN_DISTINCT_BUYERS = 5
MIN_WINDOW_RISE = 0.05
MAX_WINDOW_RISE = 1.0
MIN_NEAR_HIGH = 0.9
MIN_COIN_AGE = 2000
STAKE = SOL // 20
MIN_REAL_QUOTE = SOL
MAX_REAL_QUOTE = 30 * SOL
MAX_BIGGEST_BUYER = 0.4
TAKE_PROFIT = 0.15
STOP_LOSS = 0.06
TRAIL_BACK = 0.06
TRAIL_TRIGGER = 0.03
MAX_HOLD = 200
MAX_SLIPPAGE = 10_000
PROTOCOL_FEE_BPS = 95
CREATOR_FEE_BPS = 30
TAPE_KEEP = 400
PRICE_KEEP = 600


def _ceil_div(numerator, denominator):
    return -(-numerator // denominator)


class PaperBot:
    def __init__(self):
        self.born = {}
        self.creator = {}
        self.tape = {}
        self.prices = {}
        self.best_value = {}
        self.fill_slot = {}
        self.selling = set()
        self.traded = set()

    def note_events(self, batch):
        slot = batch["slot"]
        order = []
        for event in batch["events"]:
            mint = event["mint"]
            if event["event"] == "CreateEvent":
                self.born[mint] = event["slot"]
                self.creator[mint] = event.get("creator")
            elif event["event"] == "TradeEvent":
                price = int(event["virtual_quote_reserves"]) / int(event["virtual_token_reserves"])
                rows = self.tape.setdefault(mint, [])
                rows.append((event["slot"], bool(event.get("is_buy")),
                             int(event.get("quote_amount", 0)), event.get("user")))
                if len(rows) > TAPE_KEEP:
                    del rows[:len(rows) - TAPE_KEEP]
                trail = self.prices.setdefault(mint, [])
                trail.append((slot, price))
                if len(trail) > PRICE_KEEP:
                    del trail[:len(trail) - PRICE_KEEP]
                if mint not in order:
                    order.append(mint)
        return order

    def note_fills(self, batch):
        held = batch_state_positions(batch)
        for fill in batch["fills"]:
            mint = fill["mint"]
            if fill["side"] == "buy":
                if fill["status"] == "filled":
                    self.fill_slot[mint] = fill["slot"]
            elif fill["side"] == "sell":
                # A rejected or failed sell must free the exit guard too, or the
                # position could never be sold again; a filled one also clears
                # its peak tracking once the account no longer holds it.
                self.selling.discard(mint)
                if fill["status"] == "filled" and mint not in held:
                    self.best_value.pop(mint, None)
                    assert mint not in self.selling

    def exit_value(self, state, mint, tokens):
        curve = state.curves.get(mint)
        if curve is None or tokens <= 0:
            return 0
        gross = (tokens * curve.virtual_quote_reserves) // (curve.virtual_token_reserves + tokens)
        fees = _ceil_div(gross * PROTOCOL_FEE_BPS, 10_000) + _ceil_div(gross * CREATOR_FEE_BPS, 10_000)
        return gross - fees if gross > fees else 0

    def tape_signal(self, mint, slot):
        rows = self.tape.get(mint)
        if not rows:
            return None
        floor = slot - SIGNAL_WINDOW
        net = 0
        buys = 0
        buyers = set()
        bought_by = {}
        for (when, is_buy, quote, user) in rows:
            if when < floor:
                continue
            if is_buy:
                net += quote
                buys += 1
                buyers.add(user)
                bought_by[user] = bought_by.get(user, 0) + quote
            else:
                net -= quote
        if buys < 3 or len(buyers) < MIN_DISTINCT_BUYERS:
            return None
        trail = self.prices.get(mint, [])
        window_open = None
        window_high = 0.0
        for (when, price) in trail:
            if when < floor:
                continue
            if window_open is None:
                window_open = price
            if price > window_high:
                window_high = price
        if window_open is None or window_open <= 0:
            return None
        bought_total = sum(bought_by.values())
        biggest = max(bought_by.values()) / bought_total if bought_total else 1.0
        return {
            "net": net,
            "open": window_open,
            "high": window_high,
            "biggest": biggest,
        }

    def decide(self, state, batch):
        self.note_fills(batch)
        slot = batch["slot"]
        traded_now = self.note_events(batch)
        orders = []
        for mint, holding in list(state.positions.items()):
            if mint in self.selling:
                continue
            cost = holding.cost_lamports
            if cost <= 0:
                continue
            value = self.exit_value(state, mint, holding.token_amount)
            if value > self.best_value.get(mint, 0):
                self.best_value[mint] = value
            peak = self.best_value.get(mint, value)
            entered = self.fill_slot.get(mint, slot)
            if value >= cost * (1 + TAKE_PROFIT):
                reason = "take-profit"
            elif value <= cost * (1 - STOP_LOSS):
                reason = "stop-loss"
            elif peak >= cost * (1 + TRAIL_TRIGGER) and value <= peak * (1 - TRAIL_BACK):
                reason = "trailing-stop"
            elif slot - entered >= MAX_HOLD:
                reason = "time-limit"
            else:
                continue
            orders.append({"side": "sell", "mint": mint, "token_amount": holding.token_amount,
                           "max_slippage_bps": MAX_SLIPPAGE})
            self.selling.add(mint)
        room = 5 - state.committed_position_count()
        if room <= 0:
            return orders
        cash = state.free_cash_lamports()
        tx_fee = state.tx_fee_lamports()
        for mint in traded_now:
            if room <= 0:
                break
            if mint in state.positions or mint in self.traded:
                continue
            born = self.born.get(mint)
            if born is None or slot - born < MIN_COIN_AGE:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            real = curve.real_quote_reserves
            if real < MIN_REAL_QUOTE or real > MAX_REAL_QUOTE:
                continue
            cap = state.max_buy_lamports(mint)
            if cap < STAKE or cash < STAKE + tx_fee:
                continue
            signal = self.tape_signal(mint, slot)
            if signal is None:
                continue
            if signal["net"] < MIN_NET_INFLOW:
                continue
            now = curve.virtual_quote_reserves / curve.virtual_token_reserves
            rise = now / signal["open"] - 1
            if rise < MIN_WINDOW_RISE or rise > MAX_WINDOW_RISE:
                continue
            if signal["high"] > 0 and now < signal["high"] * MIN_NEAR_HIGH:
                continue
            if signal["biggest"] > MAX_BIGGEST_BUYER:
                continue
            size = STAKE if STAKE <= cap else cap
            orders.append({"side": "buy", "mint": mint, "quote_lamports": size,
                           "max_slippage_bps": MAX_SLIPPAGE})
            self.best_value[mint] = 0
            self.traded.add(mint)
            room -= 1
            cash -= size + tx_fee
        return orders


def batch_state_positions(batch):
    return {p["mint"] for p in batch["account"]["positions"]}


BOT = PaperBot()


def on_batch(state, batch):
    return BOT.decide(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
