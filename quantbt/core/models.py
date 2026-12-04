"""Core domain models for CryptoQuant Sim.

All timestamps are UTC milliseconds. A Bar becomes *visible* to a strategy only
at ``emit_ts == close_time`` (LEAN-style), which structurally prevents lookahead.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

LONG = "LONG"
SHORT = "SHORT"
FLAT = "FLAT"
BUY = "BUY"
SELL = "SELL"


@dataclass(frozen=True)
class Bar:
    """A single OHLCV candle. Interval is ``[open_time, close_time]`` in UTC ms."""

    symbol: str
    open_time: int
    close_time: int
    o: float
    h: float
    l: float
    c: float
    v: float
    is_closed: bool = True
    source: str = "unknown"
    interval_ms: int = 900_000
    synthetic: bool = False

    @property
    def emit_ts(self) -> int:
        """Moment at which the bar is allowed to be observed by a strategy."""
        return self.close_time

    @property
    def typical(self) -> float:
        return (self.h + self.l + self.c) / 3.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Signal:
    """A *target position* expressed by a strategy. It never contains an order."""

    ts: int                      # emit_ts of the bar that produced the signal
    symbol: str
    direction: str               # LONG / SHORT / FLAT
    target_weight: float = 0.0   # fraction of equity, 0..1
    reason: str = ""
    strategy: str = ""
    confidence: float = 1.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Order:
    """Internal simulated order. Never leaves the process."""

    id: str
    ts: int
    symbol: str
    side: str                    # BUY / SELL
    qty: float
    reason: str = ""
    strategy: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Fill:
    id: str
    order_id: str
    ts: int
    symbol: str
    side: str
    qty: float
    price: float
    notional: float
    fee: float
    slippage_bps: float
    ref_price: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Position:
    symbol: str
    qty: float = 0.0             # signed: >0 long, <0 short
    avg_price: float = 0.0
    realized_pnl: float = 0.0
    opened_ts: int = 0
    last_ts: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Trade:
    """A completed round trip (entry -> exit)."""

    trade_id: str
    symbol: str
    direction: str
    entry_ts: int
    exit_ts: int
    entry_price: float
    exit_price: float
    qty: float
    gross_pnl: float
    fees: float
    net_pnl: float
    net_pnl_pct: float
    holding_bars: int
    exit_reason: str = "signal"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EquityPoint:
    ts: int
    cash: float
    holdings_value: float
    equity: float
    drawdown: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RunResult:
    """Unified output of BacktestEngine and PaperEngine."""

    mode: str
    meta: Dict[str, Any]
    bars: List[Bar]
    signals: List[Signal]
    fills: List[Fill]
    trades: List[Trade]
    equity_curve: List[EquityPoint]
    metrics: Dict[str, Any]
    unfilled_signals: List[Signal] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)

    def summary(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "bars": len(self.bars),
            "signals": len(self.signals),
            "fills": len(self.fills),
            "trades": len(self.trades),
            "metrics": self.metrics,
        }
