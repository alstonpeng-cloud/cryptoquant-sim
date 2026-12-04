"""Execution handlers — the SAME fill/cost model is used by backtest and paper.

This deliberately fixes a known freqtrade divergence: its backtest has zero
slippage while dry-run walks the real L2 book. Here both modes instantiate the
identical ``BarFillHandler``, so a signal means the same thing everywhere.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Optional

from ..core.models import BUY, Bar, Fill, Order
from ..core.utils import clamp


@dataclass(frozen=True)
class CostModel:
    fee_taker_bps: float = 10.0
    fee_maker_bps: float = 10.0
    slippage_bps: float = 5.0
    min_notional: float = 10.0
    max_position_weight: float = 0.95
    allow_short: bool = False
    fill_price: str = "next_open"
    initial_cash: float = 10_000.0
    # 'equal_weight' spreads the strategy's target weight across all symbols;
    # 'per_symbol' applies it to every symbol independently (legacy behaviour,
    # which over-allocates by N and produces spurious cash rejections).
    position_sizing: str = "equal_weight"
    # Minimum portfolio delta (bps of equity) before a rebalance order is sent.
    rebalance_threshold_bps: float = 100.0

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "CostModel":
        c = cfg["cost"]
        return cls(
            fee_taker_bps=float(c["fee_taker_bps"]),
            fee_maker_bps=float(c["fee_maker_bps"]),
            slippage_bps=float(c["slippage_bps"]),
            min_notional=float(c["min_notional"]),
            max_position_weight=float(c["max_position_weight"]),
            allow_short=bool(c["allow_short"]),
            fill_price=str(c["fill_price"]),
            initial_cash=float(c["initial_cash"]),
            position_sizing=str(c.get("position_sizing", "equal_weight")),
            rebalance_threshold_bps=float(c.get("rebalance_threshold_bps", 100.0)),
        )

    def scaled(self, multiplier: float) -> "CostModel":
        """Cost stress test: scale fee and slippage together."""
        return CostModel(
            fee_taker_bps=self.fee_taker_bps * multiplier,
            fee_maker_bps=self.fee_maker_bps * multiplier,
            slippage_bps=self.slippage_bps * multiplier,
            min_notional=self.min_notional,
            max_position_weight=self.max_position_weight,
            allow_short=self.allow_short,
            fill_price=self.fill_price,
            initial_cash=self.initial_cash,
            position_sizing=self.position_sizing,
            rebalance_threshold_bps=self.rebalance_threshold_bps,
        )


class ExecutionHandler(ABC):
    """LEAN-style swap point. Backtest and paper both use BarFillHandler."""

    name = "base"

    @abstractmethod
    def execute(self, order: Order, bar: Bar, broker) -> Optional[Fill]:
        """Try to fill an order on ``bar``. Return None when rejected."""

    def describe(self) -> str:
        return self.name


class BarFillHandler(ExecutionHandler):
    """Next-open fill, slippage clamped inside the bar, taker fee on both sides.

    ``close`` mode fills at the next bar's close. The fill timestamp must then
    also be that bar's close time — stamping a close-price fill at bar open
    makes trades/holding periods inconsistent with the price used.
    """

    def __init__(self, cost: CostModel) -> None:
        self.cost = cost
        self.name = "bar_next_close" if cost.fill_price == "close" else "bar_next_open"
        self.rejected: list = []

    def execute(self, order: Order, bar: Bar, broker) -> Optional[Fill]:
        if order.symbol != bar.symbol:
            self.rejected.append((order.id, "symbol mismatch"))
            return None
        ref = bar.o if self.cost.fill_price == "next_open" else bar.c
        if ref <= 0:
            self.rejected.append((order.id, "non-positive reference price"))
            return None
        sign = 1.0 if order.side == BUY else -1.0
        raw = ref * (1.0 + sign * self.cost.slippage_bps / 10_000.0)
        price = clamp(raw, bar.l, bar.h)  # Backtrader-style clamp: never outside the bar
        notional = order.qty * price
        fee_rate = self.cost.fee_taker_bps / 10_000.0
        fee = notional * fee_rate
        if notional < self.cost.min_notional:
            self.rejected.append((order.id, f"below min_notional ({notional:.2f})"))
            return None
        if order.side == BUY:
            if broker.cash + 1e-9 < notional + fee:
                self.rejected.append((order.id, "insufficient cash"))
                return None
        else:
            pos_qty = broker.position_qty(order.symbol)
            if not self.cost.allow_short and pos_qty < order.qty - 1e-9:
                self.rejected.append((order.id, "insufficient position / short disabled"))
                return None
        actual_slip_bps = sign * (price / ref - 1.0) * 10_000.0
        fill_ts = bar.close_time if self.cost.fill_price == "close" else bar.open_time
        fill = Fill(
            id=f"F{len(broker.fills) + 1:06d}", order_id=order.id, ts=fill_ts,
            symbol=order.symbol, side=order.side, qty=order.qty, price=price,
            notional=notional, fee=fee, slippage_bps=actual_slip_bps, ref_price=ref,
        )
        broker.apply_fill(fill, bar)
        return fill
