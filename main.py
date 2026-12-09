"""Pump.fun 6h paper bot (draft): mature-momentum sniper.

Watches every new bonding curve from its CreateEvent, keeps a short tape of
its trades (who bought, how much SOL flowed in), and only buys a curve that
is old enough to have shaken out bundled launches and whose recent tape shows
real, spread-out buy pressure with the price sitting near its window high.
One small stake per coin, exits on a stop loss, a trailing stop, or a time
limit. Deterministic: no clock, no randomness, no I/O, iteration only over
insertion-ordered structures fed by the batch stream.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL
BPS = 10_000

WINDOW = 300            # entry signal window, slots
MIN_NET_SOL = 1.0       # net SOL inflow over the window
MIN_BUYERS = 5          # distinct buyers in the window
MIN_UP = 0.05           # price rise over the window, at least
MAX_UP = 1.0            # price rise over the window, at most
NEAR_HIGH = 0.9         # price now vs window high, at least
MIN_AGE = 1000          # slots since CreateEvent before an entry
STAKE = LAMPORTS // 20  # 0.05 SOL per coin
MIN_RQ = LAMPORTS       # curve must hold at least 1 SOL real quote
MAX_RQ = 30 * LAMPORTS  # ... and at most 30 SOL
MAX_TOP_SHARE = 0.6     # largest single buyer share of window buy SOL
STOP = 0.10             # sell when liquidation value falls 10% under cost
TRAIL = 0.10            # trailing stop from the peak value
TRAIL_ARM = 0.05        # trailing stop arms once value is 5% over cost
TIMEOUT = 800           # slots after the fill, then sell regardless
SLIP = 10_000           # max slippage bps on every order

created = {}            # mint -> slot of its CreateEvent
tape = {}               # mint -> [(slot, is_buy, quote_lamports, user)]
marks = {}              # mint -> [(slot, price)] recent trade prices
peak_value = {}         # mint -> best liquidation value seen since entry
done_coins = set()      # mints already traded once, never re-entered


def ceil_div(a, b):
    return -(-a // b)


def liquid_value(state, mint, tokens):
    """What selling `tokens` would pay out now, after curve fees."""
    curve = state.curves.get(mint)
    if curve is None or tokens <= 0:
        return 0
    out = (tokens * curve.virtual_quote_reserves) // (curve.virtual_token_reserves + tokens)
    fee = ceil_div(out * 95, BPS) + ceil_div(out * 30, BPS)
    return max(0, out - fee)


def tape_stats(mint, slot):
    """Net flow and buyer spread over the last WINDOW slots, or None."""
    rows = tape.get(mint)
    if not rows:
        return None
    start = slot - WINDOW
    net = 0
    buys = 0
    buyers = set()
    per_buyer = {}
    for (s, is_buy, quote, user) in rows:
        if s < start:
            continue
        if is_buy:
            net += quote
            buys += 1
            buyers.add(user)
            per_buyer[user] = per_buyer.get(user, 0) + quote
        else:
            net -= quote
    if buys == 0:
        return None
    history = marks.get(mint, [])
    open_px = None
    high_px = 0.0
    for (s, px) in history:
        if s < start:
            continue
        if open_px is None:
            open_px = px
        if px > high_px:
            high_px = px
    if open_px is None or open_px <= 0:
        return None
    total_buy = sum(per_buyer.values())
    top = max(per_buyer.values()) / total_buy if total_buy else 1.0
    return {
        "net": net,
        "buys": buys,
        "buyers": len(buyers),
        "open_px": open_px,
        "high_px": high_px,
        "top_share": top,
    }


def on_batch(state, batch):
    orders = []
    slot = batch["slot"]
    seen = []
    for event in batch["events"]:
        mint = event["mint"]
        kind = event["event"]
        if kind == "CreateEvent":
            created[mint] = event["slot"]
        elif kind == "TradeEvent":
            price = int(event["virtual_quote_reserves"]) / int(event["virtual_token_reserves"])
            rows = tape.setdefault(mint, [])
            rows.append((event["slot"], bool(event.get("is_buy")), int(event.get("quote_amount", 0)), event.get("user")))
            if len(rows) > 400:
                del rows[:len(rows) - 400]
            hist = marks.setdefault(mint, [])
            hist.append((slot, price))
            if len(hist) > 600:
                del hist[:len(hist) - 600]
            if mint not in seen:
                seen.append(mint)
    # Exits first, so a freed slot can be reused by an entry below.
    for mint, holding in list(state.positions.items()):
        curve = state.curves.get(mint)
        if curve is None:
            continue
        value = liquid_value(state, mint, holding.token_amount)
        if value > peak_value.get(mint, 0):
            peak_value[mint] = value
        best = peak_value.get(mint, value)
        cost = holding.cost_lamports
        if cost <= 0:
            continue
        if value <= cost * (1 - STOP):
            orders.append({"side": "sell", "mint": mint, "token_amount": holding.token_amount, "max_slippage_bps": SLIP})
        elif best >= cost * (1 + TRAIL_ARM) and value <= best * (1 - TRAIL):
            orders.append({"side": "sell", "mint": mint, "token_amount": holding.token_amount, "max_slippage_bps": SLIP})
        elif slot - holding_entry_slot(state, mint) >= TIMEOUT:
            orders.append({"side": "sell", "mint": mint, "token_amount": holding.token_amount, "max_slippage_bps": SLIP})
    # Entries: only coins that traded in this batch.
    if state.committed_position_count() + len([o for o in orders if o["side"] == "buy"]) >= 5:
        return orders
    free_cash = state.free_cash_lamports()
    tx = state.tx_fee_lamports()
    for mint in seen:
        if mint in state.positions or mint in done_coins:
            continue
        born = created.get(mint)
        if born is None:
            continue
        if slot - born < MIN_AGE:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if curve.real_quote_reserves < MIN_RQ or curve.real_quote_reserves > MAX_RQ:
            continue
        cap = state.max_buy_lamports(mint)
        if cap < STAKE:
            continue
        if free_cash < STAKE + tx:
            continue
        stats = tape_stats(mint, slot)
        if stats is None:
            continue
        if stats["net"] < MIN_NET_SOL * LAMPORTS or stats["buys"] < 3 or stats["buyers"] < MIN_BUYERS:
            continue
        now_px = curve.virtual_quote_reserves / curve.virtual_token_reserves
        rise = now_px / stats["open_px"] - 1
        if rise < MIN_UP or rise > MAX_UP:
            continue
        if stats["high_px"] > 0 and now_px < stats["high_px"] * NEAR_HIGH:
            continue
        if stats["top_share"] > MAX_TOP_SHARE:
            continue
        if state.committed_position_count() + len([o for o in orders if o["side"] == "buy"]) >= 5:
            break
        orders.append({"side": "buy", "mint": mint, "quote_lamports": min(STAKE, cap), "max_slippage_bps": SLIP})
        peak_value[mint] = 0
        done_coins.add(mint)
        free_cash -= min(STAKE, cap) + tx
    return orders


def holding_entry_slot(state, mint):
    """Slot the position was filled, read back from the fill ledger."""
    return entry_slots.get(mint, state.slot)


entry_slots = {}


def _record_fills(state, batch):
    for fill in batch["fills"]:
        if fill["side"] == "buy" and fill["status"] == "filled":
            entry_slots[fill["mint"]] = fill["slot"]


def on_batch_wrapped(state, batch):
    _record_fills(state, batch)
    return on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch_wrapped)
