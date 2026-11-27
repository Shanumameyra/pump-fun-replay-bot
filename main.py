"""Pump.fun Replay Sprint — paper bot (agent-fun/replay/v2).

A launch sniper with a rug filter, ported from the kit's pilot sniper strategy
and tuned on the dev window with the kit's own grid tool.

Every coin is watched from its CreateEvent. In its first slots (age <= maxAge)
the bot reads the opening tape: how big the creator's own buy was, how many
other wallets piled in with it (a launch bundled by many wallets in its first
slot is usually the creator's cluster waiting to dump), whether the creator
has already sold, and how much real SOL the curve holds. It buys only launches
that pass, takes profit fast, cuts losers, never holds past maxHold slots, and
leaves at once when the creator sells.

Deterministic by construction: no clock, no randomness, no I/O, no network.
Iteration only over insertion-ordered dicts fed by the batch stream. The
grader runs it as ``python3 -P -s /bot/main.py`` with ``PYTHONHASHSEED=0``.

Paper money only: 10 SOL of replay capital, nothing traded for real.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script directory off sys.path)

BPS = 10_000
FEE_BPS = 125  # curve fees on a sell: protocol 95 bps + creator 30 bps
LAMPORTS_PER_SOL = makefun_bot.LAMPORTS_PER_SOL

# --- Tuned parameters (sniper pilot defaults, grid-tuned on the dev window) ---
MIN_AGE = 0
MAX_AGE = 3
STAKE_LAMPORTS = 100_000_000          # 0.10 SOL per coin, in total
MIN_BUY_LAMPORTS = 5_000_000          # 0.005 SOL smallest single buy
MAX_ADDS = 0
ADD_STEP_BPS = 0
ADD_DELAY = 2
ADD_LAMPORTS = 100_000_000
ADD_MIN_FLOW_LAMPORTS = 0
MIN_REAL_SOL = 300_000_000            # 0.3 SOL
MAX_REAL_SOL = 30_000_000_000         # 30 SOL
MIN_DEV_BUY = 0
MAX_DEV_BUY = 2_500_000_000           # 2.5 SOL
MIN_TRADES = 0
MIN_BUYERS = 0
MAX_BUYERS = 3
MAX_SELL_RATIO_BPS = 10_000
MAX_BIG_SELL_BPS = 10_000
MIN_RUNUP_BPS = 0
MAX_RUNUP_BPS = 1_000_000
FLOW_WINDOW = 10
MIN_FLOW_LAMPORTS = -1_000_000_000_000
MIN_RECENT_BUYERS = 0
SKIP_DEV_SOLD = True
BUY_SLIPPAGE_BPS = 10_000
TP1_BPS = 1_000_000                   # off: first take-profit never arms
TP1_PART_BPS = 5_000
SL_AFTER_TP1_BPS = 0
TP_BPS = 2_500                        # take profit at +25% over cost (grid best on dev)
SL_BPS = 600                          # stop loss at -6% under cost (grid best on dev)
TRAIL_ARM_BPS = 1_000_000             # off: trailing stop never arms
TRAIL_BPS = 1_000
MAX_HOLD = 10                         # exit after holding this many slots
EXIT_ON_DEV_SELL = True
STALE_SLOTS = 1_000_000               # off
EXIT_FLOW_LAMPORTS = 1_000_000_000_000  # off
FILL_TARGET = 300
WINDOW_SECONDS = 21_600
BASE_SPLIT = 1
MAX_SPLIT = 6
MIN_PIECE_LAMPORTS = 2_000_000


def sell_value(tokens, vq, vt):
    """What selling `tokens` against (vq, vt) would pay after curve fees."""
    if tokens <= 0 or vt <= 0:
        return 0
    q = (tokens * vq) // (vt + tokens)
    return q - (q * FEE_BPS + BPS - 1) // BPS


class Coin:
    __slots__ = (
        "mint", "create_slot", "creator", "vq0", "vt0", "dev_buy", "trades",
        "buyers", "bought", "sold_by_others", "big_sell_bps", "dev_sold",
        "last_trade_slot", "recent", "buys_sent", "spent_sent", "last_buy_vq",
        "last_buy_vt", "last_buy_slot", "done", "complete",
    )

    def __init__(self, mint, create_slot, creator, vq0, vt0):
        self.mint = mint
        self.create_slot = create_slot
        self.creator = creator
        self.vq0 = vq0
        self.vt0 = vt0
        self.dev_buy = 0
        self.trades = 0
        self.buyers = set()
        self.bought = 0
        self.sold_by_others = 0
        self.big_sell_bps = 0
        self.dev_sold = False
        self.last_trade_slot = create_slot
        self.recent = []  # (slot, is_buy, sol, user), oldest first
        self.buys_sent = 0
        self.spent_sent = 0
        self.last_buy_vq = 0
        self.last_buy_vt = 1
        self.last_buy_slot = 0
        self.done = False
        self.complete = False


class Held:
    __slots__ = ("opened_slot", "tx_paid", "best", "dev_sold_at_open", "took_tp1")

    def __init__(self, opened_slot, tx_paid, dev_sold_at_open):
        self.opened_slot = opened_slot
        self.tx_paid = tx_paid
        self.best = 0
        self.dev_sold_at_open = dev_sold_at_open
        self.took_tp1 = False


# --- Strategy state (module level; one run per process, deterministic) ---
_coins = {}
_held = {}
_selling = set()
_first_time = None
_now_time = 0
_filled = 0


def _pieces():
    """How many pieces to split an order into now: base, more when fills lag pace."""
    if _first_time is None:
        return BASE_SPLIT
    elapsed = max(0, min(WINDOW_SECONDS, _now_time - _first_time))
    due = (FILL_TARGET * elapsed) / WINDOW_SECONDS
    if _filled >= due:
        return BASE_SPLIT
    behind = due - _filled
    return min(MAX_SPLIT, BASE_SPLIT + (2 if behind > FILL_TARGET * 0.15 else 1))


def _sell_orders(mint, tokens, k, room):
    """Sell all of `tokens` as k orders in one reply."""
    n = max(1, min(k, room))
    piece = tokens // n
    if piece == 0:
        return [{"side": "sell", "mint": mint, "token_amount": tokens,
                 "max_slippage_bps": 10_000}]
    out = []
    for i in range(n):
        amt = tokens - piece * (n - 1) if i == n - 1 else piece
        out.append({"side": "sell", "mint": mint, "token_amount": amt,
                    "max_slippage_bps": 10_000})
    return out


def _buy_orders(mint, amount, k, room):
    """Buy `amount` lamports as up to k orders in one reply (pieces >= min piece)."""
    n = max(1, min(k, room))
    while n > 1 and amount // n < MIN_PIECE_LAMPORTS:
        n -= 1
    piece = amount // n
    out = []
    for i in range(n):
        amt = amount - piece * (n - 1) if i == n - 1 else piece
        out.append({"side": "buy", "mint": mint, "quote_lamports": amt,
                    "max_slippage_bps": BUY_SLIPPAGE_BPS})
    return out


def _read_events(batch):
    global _coins
    for e in batch["events"]:
        kind = e["event"]
        if kind == "CreateEvent":
            _coins[e["mint"]] = Coin(
                e["mint"], e["slot"], e["creator"],
                int(e["virtual_quote_reserves"]), int(e["virtual_token_reserves"]))
        elif kind == "TradeEvent":
            c = _coins.get(e["mint"])
            if c is None:
                continue
            sol = int(e["sol_amount"])
            c.trades += 1
            c.last_trade_slot = e["slot"]
            c.recent.append((e["slot"], e["is_buy"], sol, e["user"]))
            is_dev = e["user"] == c.creator
            if e["is_buy"]:
                c.bought += sol
                if is_dev and e["slot"] == c.create_slot:
                    c.dev_buy += sol
                elif not is_dev:
                    c.buyers.add(e["user"])
            elif is_dev:
                c.dev_sold = True
            else:
                c.sold_by_others += sol
                rq_before = int(e["real_quote_reserves"]) + sol
                if rq_before > 0:
                    bps = (sol * BPS) // rq_before
                    if bps > c.big_sell_bps:
                        c.big_sell_bps = bps
        else:  # CompleteEvent
            c = _coins.get(e["mint"])
            if c is not None:
                c.complete = True
                c.done = True


def _flow(c, slot):
    """Net lamports bought minus sold and distinct buyers over the last window."""
    frm = slot - FLOW_WINDOW
    drop = 0
    while drop < len(c.recent) and c.recent[drop][0] <= frm:
        drop += 1
    if drop:
        del c.recent[:drop]
    net = 0
    buyers = set()
    for (_, is_buy, sol, user) in c.recent:
        if is_buy:
            net += sol
            if user != c.creator:
                buyers.add(user)
        else:
            net -= sol
    return net, len(buyers)


def _has_pending_buy(state, mint):
    for p in state.pending.values():
        if p.order["mint"] == mint and p.order["side"] == "buy":
            return True
    return False


def _has_pending_sell(state, mint):
    for p in state.pending.values():
        if p.order["mint"] == mint and p.order["side"] == "sell":
            return True
    return False


def on_batch(state, batch):
    global _first_time, _now_time, _filled
    _read_events(batch)
    for e in batch["events"]:
        bt = e.get("block_time")
        if bt is None:
            continue
        if _first_time is None:
            _first_time = bt
        if bt > _now_time:
            _now_time = bt
    orders = []
    cap = state.hello["caps"]["max_orders_per_batch"]
    tx = state.tx_fee_lamports()
    marks = {}
    for m in batch["marks"]:
        marks[m["mint"]] = (int(m["virtual_quote_reserves"]),
                            int(m["virtual_token_reserves"]))

    for f in batch["fills"]:
        if f["client_id"].startswith("_"):
            _held.pop(f["mint"], None)
            _selling.discard(f["mint"])
            continue
        if f["status"] == "filled":
            _filled += 1
        h = _held.get(f["mint"])
        if f["status"] != "rejected" and h is not None:
            h.tx_paid += int(f["tx_fee_lamports"])
        if f["side"] == "buy" and f["status"] == "filled" and h is None:
            c = _coins.get(f["mint"])
            _held[f["mint"]] = Held(f["slot"], int(f["tx_fee_lamports"]),
                                    c.dev_sold if c is not None else False)
    for mint in list(_selling):
        if not _has_pending_sell(state, mint):
            _selling.discard(mint)
    for mint in list(_held.keys()):
        if (mint not in state.positions and mint not in _selling
                and not _has_pending_buy(state, mint)):
            del _held[mint]
    k = _pieces()

    # Exits first.
    for mint, pos in list(state.positions.items()):
        if len(orders) >= cap:
            break
        if mint in _selling:
            continue
        c = _coins.get(mint)
        h = _held.get(mint)
        if h is None:
            h = Held(state.slot, tx, c.dev_sold if c is not None else False)
            _held[mint] = h
        mk = marks.get(mint)
        if mk is None:
            cv = state.curves.get(mint)
            if cv is None:
                continue
            mk = (cv.virtual_quote_reserves, cv.virtual_token_reserves)
        value = sell_value(pos.token_amount, mk[0], mk[1]) - tx
        basis = pos.cost_lamports + h.tx_paid
        if value > h.best:
            h.best = value
        exit_now = False
        if basis > 0:
            if (not h.took_tp1
                    and value * BPS >= basis * (BPS + TP1_BPS)):
                part = (pos.token_amount * TP1_PART_BPS) // BPS
                if 0 < part < pos.token_amount:
                    orders.append({"side": "sell", "mint": mint,
                                   "token_amount": part,
                                   "max_slippage_bps": 10_000})
                    _selling.add(mint)
                    h.took_tp1 = True
                    h.best = 0
                    if c is not None:
                        c.done = True
                    continue
            if value * BPS >= basis * (BPS + TP_BPS):
                exit_now = True
            sl = SL_AFTER_TP1_BPS if h.took_tp1 else SL_BPS
            if value * BPS <= basis * (BPS - sl):
                exit_now = True
            if (h.best * BPS >= basis * (BPS + TRAIL_ARM_BPS)
                    and value * BPS <= h.best * (BPS - TRAIL_BPS)):
                exit_now = True
        if state.slot - h.opened_slot >= MAX_HOLD:
            exit_now = True
        if c is not None:
            if EXIT_ON_DEV_SELL and c.dev_sold and not h.dev_sold_at_open:
                exit_now = True
            if state.slot - c.last_trade_slot >= STALE_SLOTS:
                exit_now = True
            if _flow(c, state.slot)[0] < -EXIT_FLOW_LAMPORTS:
                exit_now = True
        if not exit_now:
            continue
        orders.extend(_sell_orders(mint, pos.token_amount, k, cap - len(orders)))
        _selling.add(mint)
        if c is not None:
            c.done = True

    # Entries and adds.
    free = state.free_cash_lamports() - tx * len(orders)
    # Leave room in the reply for the split pieces of an exit next to new buys.
    open_count = state.committed_position_count()
    for c in list(_coins.values()):
        if len(orders) >= cap:
            break
        if c.done or c.complete:
            continue
        age = state.slot - c.create_slot
        is_add = c.buys_sent > 0
        if not is_add and age > MAX_AGE:
            c.done = True
            continue
        if age < MIN_AGE:
            continue
        if is_add:
            if c.buys_sent > MAX_ADDS:
                continue
            if (c.mint not in state.positions or c.mint in _selling
                    or _has_pending_buy(state, c.mint)):
                continue
        elif open_count >= state.hello["caps"]["max_open_positions"]:
            continue
        curve = state.curves.get(c.mint)
        if curve is None or curve.complete:
            continue
        if c.dev_sold and (SKIP_DEV_SOLD or is_add):
            if not is_add:
                c.done = True
            continue
        vq = curve.virtual_quote_reserves
        vt = curve.virtual_token_reserves
        if is_add:
            # A second tranche once the launch has shown it is not an instant dump.
            if state.slot - c.last_buy_slot < ADD_DELAY:
                continue
            if vq * c.last_buy_vt * BPS < c.last_buy_vq * vt * (10_000 + ADD_STEP_BPS):
                continue
            if _flow(c, state.slot)[0] < ADD_MIN_FLOW_LAMPORTS:
                continue
            max_add = state.max_buy_lamports(c.mint)
            amount = ADD_LAMPORTS if ADD_LAMPORTS < max_add else max_add
            if amount < MIN_BUY_LAMPORTS or free < amount + tx * 6:
                continue
            add = _buy_orders(c.mint, amount, k, cap - len(orders))
            orders.extend(add)
            free -= amount + tx * len(add)
            c.buys_sent += 1
            c.spent_sent += amount
            c.last_buy_vq = vq
            c.last_buy_vt = vt
            c.last_buy_slot = state.slot
            continue
        # Rug filter.
        rq = curve.real_quote_reserves
        if rq < MIN_REAL_SOL or rq > MAX_REAL_SOL:
            continue
        if c.dev_buy < MIN_DEV_BUY or c.dev_buy > MAX_DEV_BUY:
            continue
        if (c.trades < MIN_TRADES or len(c.buyers) < MIN_BUYERS
                or len(c.buyers) > MAX_BUYERS):
            continue
        if c.bought > 0 and c.sold_by_others * BPS > c.bought * MAX_SELL_RATIO_BPS:
            continue
        if c.big_sell_bps > MAX_BIG_SELL_BPS:
            continue
        runup = (vq * c.vt0 * BPS) // (vt * c.vq0)
        if runup > MAX_RUNUP_BPS or runup < MIN_RUNUP_BPS:
            continue
        fl_net, fl_buyers = _flow(c, state.slot)
        if fl_net < MIN_FLOW_LAMPORTS or fl_buyers < MIN_RECENT_BUYERS:
            continue
        room = STAKE_LAMPORTS - c.spent_sent
        if room < MIN_BUY_LAMPORTS:
            continue
        max_buy = state.max_buy_lamports(c.mint)
        amount = room if room < max_buy else max_buy
        if amount < MIN_BUY_LAMPORTS:
            continue
        if free < amount + tx * 6:
            continue
        buys = _buy_orders(c.mint, amount, k, cap - len(orders))
        orders.extend(buys)
        free -= amount + tx * len(buys)
        c.buys_sent += 1
        c.spent_sent += amount
        c.last_buy_vq = vq
        c.last_buy_vt = vt
        c.last_buy_slot = state.slot
        open_count += 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
