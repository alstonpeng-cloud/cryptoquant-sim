"""Simulated broker: cash, signed positions, fills, round-trip trades, equity curve.

The accounting identity ``equity == cash + sum(position_qty * close)`` is
recomputed on every bar and asserted by tests (PRD AC-04).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..core.models import (
    BUY, SELL, LONG, SHORT, Bar, EquityPoint, Fill, Order, Position, Signal, Trade,
)
from .handlers import CostModel


class SimBroker:
    def __init__(self, cost: CostModel) -> None:
        self.cost = cost
        self.cash = cost.initial_cash
        self.initial_cash = cost.initial_cash
        self.positions: Dict[str, Position] = {}
        self.fills: List[Fill] = []
        self.trades: List[Trade] = []
        self.equity_curve: List[EquityPoint] = []
        self.exposure_bars = 0
        self.peak_equity = cost.initial_cash
        self._lots: Dict[str, Dict[str, Any]] = {}
        self._order_seq = 0
        self._fill_seq = 0
        self.bar_index = 0
        # Set by the engines once the actual symbol series are known.
        self.symbol_count = 1

    # ---- positions ---------------------------------------------------
    def position_qty(self, symbol: str) -> float:
        p = self.positions.get(symbol)
        return p.qty if p else 0.0

    def _pos(self, symbol: str) -> Position:
        if symbol not in self.positions:
            self.positions[symbol] = Position(symbol=symbol)
        return self.positions[symbol]

    def equity(self, prices: Dict[str, float]) -> tuple:
        holdings = sum(p.qty * prices.get(s, p.avg_price) for s, p in self.positions.items())
        return self.cash, holdings, self.cash + holdings

    # ---- order construction ------------------------------------------
    def make_order(self, signal: Signal, ref_price: float, equity_value: float) -> Optional[Order]:
        """Translate a target-weight Signal into one simulated order (or None)."""
        if ref_price <= 0 or equity_value <= 0:
            return None
        direction = signal.direction
        if direction == SHORT and not self.cost.allow_short:
            direction = "FLAT"
        if direction == "FLAT":
            target_w = 0.0
        else:
            target_w = min(max(signal.target_weight, 0.0), self.cost.max_position_weight)
            # A target weight is a PORTFOLIO weight. With N symbols every
            # strategy emits it independently, so applying it per symbol would
            # request N x the account equity and cause mass cash rejections.
            if self.cost.position_sizing == "equal_weight":
                target_w /= max(1, self.symbol_count)
            if direction == SHORT:
                target_w = -target_w
        target_notional = equity_value * target_w
        current_notional = self.position_qty(signal.symbol) * ref_price
        delta = target_notional - current_notional
        threshold = max(self.cost.min_notional,
                        equity_value * self.cost.rebalance_threshold_bps / 10_000.0)
        if abs(delta) < threshold:
            return None
        qty = abs(delta) / ref_price
        side = BUY if delta > 0 else SELL
        if side == SELL and not self.cost.allow_short:
            held = self.position_qty(signal.symbol)
            if held <= 0:
                return None
            qty = min(qty, held)
        self._order_seq += 1
        return Order(
            id=f"O{self._order_seq:06d}", ts=signal.ts, symbol=signal.symbol,
            side=side, qty=qty, reason=signal.reason, strategy=signal.strategy,
        )

    # ---- fill application --------------------------------------------
    def apply_fill(self, fill: Fill, bar: Bar) -> None:
        pos = self._pos(fill.symbol)
        self.fills.append(fill)
        if fill.side == BUY:
            self.cash -= fill.notional + fill.fee
            self._increase_position(pos, fill.qty, fill.price, fill.fee, +1, bar)
        else:
            self.cash += fill.notional - fill.fee
            self._increase_position(pos, -fill.qty, fill.price, fill.fee, -1, bar)
        assert self.cash >= -1e-6, "cash must never go negative"

    def _increase_position(self, pos: Position, signed_qty: float, price: float,
                           fee: float, sign: int, bar: Bar) -> None:
        """Handle adds, reductions and reversals with correct weighted avg price."""
        old = pos.qty
        if old != 0 and (old > 0) != (signed_qty > 0):
            # crossing zero: close part first
            close_qty = min(abs(old), abs(signed_qty))
            total = abs(signed_qty)
            self._close_part(pos, close_qty, price, fee * close_qty / total, bar)
            rem = total - close_qty
            if rem > 1e-12:
                self._open_part(pos, rem * sign, price, fee * rem / total, bar)
        else:
            self._open_part(pos, signed_qty, price, fee, bar)
        if abs(pos.qty) < 1e-12:
            pos.qty = 0.0
            pos.avg_price = 0.0

    def _open_part(self, pos: Position, signed_qty: float, price: float,
                   fee: float, bar: Bar) -> None:
        old_abs = abs(pos.qty)
        new_abs = old_abs + abs(signed_qty)
        pos.avg_price = (pos.avg_price * old_abs + price * abs(signed_qty)) / new_abs
        pos.qty = signed_qty + pos.qty
        if old_abs < 1e-12:
            pos.opened_ts = bar.open_time
        lot = self._lots.setdefault(pos.symbol, {
            "direction": LONG if signed_qty > 0 else SHORT,
            "entry_ts": bar.open_time, "entry_price": price, "qty": 0.0,
            "fees": 0.0, "entry_index": self.bar_index,
        })
        if lot["qty"] < 1e-12:
            lot.update({
                "direction": LONG if signed_qty > 0 else SHORT,
                "entry_ts": bar.open_time, "entry_price": price, "qty": 0.0,
                "fees": 0.0, "entry_index": self.bar_index,
            })
        lot["entry_price"] = (lot["entry_price"] * lot["qty"] + price * abs(signed_qty)) / (lot["qty"] + abs(signed_qty))
        lot["qty"] += abs(signed_qty)
        lot["fees"] += fee

    def _close_part(self, pos: Position, close_qty: float, price: float,
                    fee: float, bar: Bar) -> None:
        lot = self._lots.get(pos.symbol)
        if lot is None or lot["qty"] <= 0:
            return
        ratio = min(1.0, close_qty / lot["qty"])
        entry_price = lot["entry_price"]
        direction = lot["direction"]
        qty = lot["qty"] * ratio
        gross = (price - entry_price) * qty * (1.0 if direction == LONG else -1.0)
        entry_fee = lot["fees"] * ratio
        fees = entry_fee + fee
        net = gross - fees
        basis = entry_price * qty
        self._fill_seq += 1
        self.trades.append(Trade(
            trade_id=f"T{self._fill_seq:06d}", symbol=pos.symbol, direction=direction,
            entry_ts=lot["entry_ts"], exit_ts=bar.open_time,
            entry_price=entry_price, exit_price=price, qty=qty,
            gross_pnl=gross, fees=fees, net_pnl=net,
            net_pnl_pct=(net / basis * 100.0) if basis > 0 else 0.0,
            holding_bars=max(0, self.bar_index - lot["entry_index"]),
            exit_reason="signal",
        ))
        pos.realized_pnl += net
        lot["qty"] -= qty
        lot["fees"] -= entry_fee
        pos.qty = pos.qty - close_qty * (1.0 if pos.qty > 0 else -1.0)
        pos.last_ts = bar.open_time

    # ---- mark to market ----------------------------------------------
    def mark(self, ts: int, prices: Dict[str, float]) -> EquityPoint:
        cash, holdings, eq = self.equity(prices)
        self.peak_equity = max(self.peak_equity, eq)
        dd = (eq / self.peak_equity - 1.0) if self.peak_equity > 0 else 0.0
        point = EquityPoint(ts=ts, cash=cash, holdings_value=holdings, equity=eq, drawdown=dd)
        self.equity_curve.append(point)
        if abs(holdings) > 1e-9:
            self.exposure_bars += 1
        return point

    def snapshot(self) -> Dict[str, Any]:
        return {
            "cash": round(self.cash, 4),
            "positions": {s: p.to_dict() for s, p in self.positions.items()},
            "fills": len(self.fills), "trades": len(self.trades),
        }
