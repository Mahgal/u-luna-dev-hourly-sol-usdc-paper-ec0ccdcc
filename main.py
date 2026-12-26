"""Hourly SOL/USDC Paper Trading: dip-buying bot.

Gate, from the official kit: agent-fun/bars-replay/v1 over
stdin/stdout, 7 symbols on 1h bars, 72h final window,
10,000 USDC paper capital, max 25% weight per symbol, no
shorts. Guardrails: at least 8 trades, max drawdown 25%.
Ranked by net PnL; prizes only above buy-and-hold.

Strategy — buy the dip, but only in an uptrend:
- For each symbol keep 24h of closes. A dip is a z-score
  below -1.2 against that window's mean, while the 24h
  trend (last close vs the close 24 bars back, or the
  earliest known) is not down more than 5%. Falling knives
  in a downtrend are left alone; oversold pauses in a
  rising market are bought at 18% of equity.
- Exits are mechanical: sell when the z-score recovers
  above +0.5 (the dip has refilled), when the position is
  up 4% (take the money), or down 6% (the thesis was
  wrong). No exit waits for a rebalance day.
- A momentum sleeve guarantees the trade count and keeps
  some beta: every 12 bars the strongest 12h performer is
  held at 15% if it is not already a dip position, and
  rotated out when another symbol takes the lead.
- Buys respect the 25% weight room, cash on hand (a same-
  reply sell does not fund a buy), and pool depth: never
  more than 2% of the latest close depth in one order.
- Warm-up bars only build history; no orders then.

Deterministic: no clock, no randomness, sorted iteration.
--selftest drives synthetic bars through the same path and
checks the dip entry, the take-profit and the stop.
"""

import json
import math
import sys

USDC = 1_000_000
WINDOW = 24
DIP_Z = -1.2
EXIT_Z = 0.5
TAKE_PROFIT = 1.04
STOP = 0.94
DIP_WEIGHT = 0.18
SLEEVE_WEIGHT = 0.15
SLEEVE_EVERY = 12
MAX_DEPTH_FRACTION = 0.02


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.history = {s: [] for s in self.symbols}
        self.latest = {}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}
        self.seq = -1
        self.sleeve = None
        self._next_id = 1

    def _id(self):
        cid = f"d{self._next_id}"
        self._next_id += 1
        return cid

    def value(self, symbol, qty):
        bar = self.latest.get(symbol)
        if bar is None or qty == 0:
            return 0
        meta = self.meta[symbol]
        return (qty * int(bar["c"]) * 10 ** self.quote_scale
                // 10 ** (meta["qty_scale"] + meta["price_scale"]))

    def position_value(self, symbol):
        holding = self.positions.get(symbol)
        return self.value(symbol, holding[0]) if holding else 0

    def zscore(self, symbol):
        closes = self.history[symbol][-WINDOW:]
        if len(closes) < 12:
            return None
        mean = sum(closes) / len(closes)
        variance = sum((c - mean) ** 2 for c in closes) / len(closes)
        if variance <= 0:
            return 0.0
        return (closes[-1] - mean) / math.sqrt(variance)

    def trend_ok(self, symbol):
        closes = self.history[symbol]
        if len(closes) < 2:
            return False
        back = closes[-WINDOW] if len(closes) >= WINDOW else closes[0]
        return closes[-1] >= back * 0.95

    def depth_cap(self, symbol):
        bar = self.latest.get(symbol)
        if bar is None or not bar.get("c_depth"):
            return 0
        depth = min(int(d) for d in bar["c_depth"])
        depth_quote = depth * 10 ** self.quote_scale // USDC
        return int(depth_quote * MAX_DEPTH_FRACTION)

    def buy_order(self, symbol, weight, cash):
        target = int(self.equity * weight)
        room = int(self.equity * 0.25) - self.position_value(symbol)
        want = min(target - self.position_value(symbol),
                   room, cash, self.depth_cap(symbol))
        if want < 5 * USDC:
            return None, cash
        order = {
            "side": "buy", "client_id": self._id(),
            "symbol": symbol, "notional_quote_units": want,
            "max_slippage_bps": 150,
        }
        return order, cash - want

    def on_batch(self, batch):
        self.seq = batch["seq"]
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            self.latest[symbol] = bar
            self.history[symbol].append(int(bar["c"]))
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
            for p in account["positions"]
        }
        if self.seq < self.warmup:
            return []
        orders = []
        sold = set()

        # Mechanical exits, checked every bar.
        for symbol in sorted(self.positions):
            qty, cost = self.positions[symbol]
            worth = self.value(symbol, qty)
            z = self.zscore(symbol)
            reason = (
                cost > 0 and worth >= cost * TAKE_PROFIT
                or cost > 0 and worth <= cost * STOP
                or (z is not None and z > EXIT_Z
                    and symbol != self.sleeve)
            )
            if reason:
                orders.append({
                    "side": "sell", "client_id": self._id(),
                    "symbol": symbol, "qty": qty,
                    "max_slippage_bps": 200,
                })
                sold.add(symbol)
                if symbol == self.sleeve:
                    self.sleeve = None

        cash = self.cash
        # Dip entries, most oversold first, at most two new
        # positions a bar so one crash cannot spend it all.
        dips = []
        for symbol in self.symbols:
            if symbol in self.positions or symbol in sold:
                continue
            z = self.zscore(symbol)
            if z is not None and z < DIP_Z and self.trend_ok(symbol):
                dips.append((z, symbol))
        dips.sort()
        for _, symbol in dips[:2]:
            order, cash = self.buy_order(symbol, DIP_WEIGHT, cash)
            if order:
                orders.append(order)

        # Momentum sleeve rotation every 12 scored bars.
        seen = self.seq - self.warmup
        if seen % SLEEVE_EVERY == 0:
            ranked = []
            for symbol in self.symbols:
                closes = self.history[symbol]
                if len(closes) >= 13:
                    ranked.append(
                        (closes[-1] / closes[-13] - 1.0, symbol))
            if ranked:
                ranked.sort(key=lambda pair: (-pair[0], pair[1]))
                # If even the leader is falling hard, the
                # sleeve holds cash instead of the least-bad
                # knife; dip entries still trade the pauses.
                leader = ranked[0][1] if ranked[0][0] > -0.02 else None
                if leader != self.sleeve:
                    old = self.sleeve
                    if (old and old in self.positions
                            and old not in sold):
                        qty, _ = self.positions[old]
                        orders.append({
                            "side": "sell", "client_id": self._id(),
                            "symbol": old, "qty": qty,
                            "max_slippage_bps": 200,
                        })
                    self.sleeve = leader
                    if leader not in self.positions and leader not in sold:
                        order, cash = self.buy_order(
                            leader, SLEEVE_WEIGHT, cash)
                        if order:
                            orders.append(order)
        return orders[:16]


def run(stream_in, stream_out):
    bot = None
    for line in stream_in:
        if not line.strip():
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg)
            reply = {"type": "reply", "seq": msg["seq"],
                     "orders": orders}
            stream_out.write(
                json.dumps(reply, separators=(",", ":")) + "\n")
            stream_out.flush()
        elif kind == "done":
            return 0
    return 0


def synthetic_hello():
    symbols = ["FARTCOIN", "JITOSOL", "POPCAT", "RAY",
               "SOL", "WETH", "WIF"]
    return {
        "type": "hello", "protocol": "agent-fun/bars-replay/v1",
        "seed": "7",
        "symbols": [{"symbol": s, "mint": "x", "price_scale": 6,
                     "qty_scale": 6} for s in symbols],
        "capital": {"quote": "USDC", "quote_scale": 6,
                    "quote_units": str(10_000 * USDC)},
        "caps": {"max_open_positions": 10,
                 "max_orders_per_bar": 16,
                 "max_weight_bps": 2500},
        "warmup_bars": 0,
    }


def synthetic_batch(seq, prices, cash=10_000 * USDC, positions=()):
    bars = [{
        "symbol": s, "t": seq * 3_600_000,
        "o": str(p), "h": str(p), "l": str(p), "c": str(p),
        "v": None,
        "o_depth": [str(5_000_000 * USDC)],
        "c_depth": [str(5_000_000 * USDC)],
    } for s, p in prices.items()]
    equity = cash + sum(cost for _, _, cost in positions)
    return {
        "type": "batch", "seq": seq, "t": seq * 3_600_000,
        "bars": bars, "fills": [],
        "account": {
            "cash_quote_units": str(cash),
            "positions": [
                {"symbol": s, "qty": str(q),
                 "cost_quote_units": str(c)}
                for s, q, c in positions],
            "equity_quote_units": str(equity),
        },
    }


def selftest():
    hello = synthetic_hello()
    bot = Bot(hello)
    base = {s: 100 * USDC for s in bot.symbols}
    # SOL sits at 100 for 23 bars, then dips to 97 in one
    # bar: deeply oversold against its own window, trend
    # intact (97 >= 95% of 100) — a dip entry.
    orders = []
    for seq in range(24):
        prices = dict(base)
        if seq == 23:
            prices["SOL"] = 97 * USDC
        orders = bot.on_batch(synthetic_batch(seq, prices))
    assert any(o["side"] == "buy" and o["symbol"] == "SOL"
               for o in orders), orders
    # Take-profit: held position worth 5% over cost sells.
    bot2 = Bot(hello)
    for seq in range(13):
        bot2.on_batch(synthetic_batch(seq, base))
    held = [("SOL", 10 * 10 ** 6, 1000 * USDC)]
    prices = dict(base)
    prices["SOL"] = 105 * USDC
    orders = bot2.on_batch(synthetic_batch(
        13, prices, cash=9000 * USDC, positions=held))
    assert any(o["side"] == "sell" and o["symbol"] == "SOL"
               for o in orders), orders
    # Stop: held position worth 7% under cost sells.
    bot3 = Bot(hello)
    for seq in range(13):
        bot3.on_batch(synthetic_batch(seq, base))
    prices = dict(base)
    prices["SOL"] = 93 * USDC
    orders = bot3.on_batch(synthetic_batch(
        13, prices, cash=9000 * USDC, positions=held))
    assert any(o["side"] == "sell" and o["symbol"] == "SOL"
               for o in orders), orders
    print("selftest ok (dip entry, take-profit, stop)")
    return 0


def main(argv):
    if "--selftest" in argv:
        return selftest()
    return run(sys.stdin, sys.stdout)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
