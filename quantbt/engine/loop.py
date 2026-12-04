"""Shared event loop for BOTH modes — guarantees backtest/paper signal parity.

Order of operations at each timestamp (critical for lookahead safety):

  1. Execute orders queued by the *previous* bar using THIS bar's open
     (next-open fill, never the bar that produced the signal).
  2. Mark the portfolio to market at this bar's close.
  3. Let strategies observe a physically clamped BarView and emit signals.
  4. Queue resulting orders for the NEXT bar.

The last bar's signals are explicitly discarded as unfilled because there is
no future bar on which they could be executed (PRD AC-06.4).
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ..core.models import Bar, Order, Signal
from ..data.base import BarView
from .broker import SimBroker
from .handlers import ExecutionHandler


def build_timeline(bars_by_symbol: Dict[str, List[Bar]]):
    """Merge multiple symbol series into chronological steps.

    Yields ``(ts, bars_at_ts, views)`` where ``views[symbol]`` is clamped to
    ``index + 1`` — the strategy can see the current bar and its past, nothing else.
    """
    series = {s: b for s, b in bars_by_symbol.items() if b}
    if not series:
        return []
    ptr = {s: 0 for s in series}
    out = []
    while True:
        active = [series[s][ptr[s]].open_time for s in series if ptr[s] < len(series[s])]
        if not active:
            break
        ts = min(active)
        bars_at_ts: Dict[str, Bar] = {}
        views: Dict[str, BarView] = {}
        for s, bars in series.items():
            i = ptr[s]
            if i < len(bars) and bars[i].open_time == ts:
                bars_at_ts[s] = bars[i]
                views[s] = BarView(bars, i + 1)
                ptr[s] += 1
        out.append((ts, bars_at_ts, views))
    return out


class CoreLoop:
    """Mode-agnostic signal + fill loop. BacktestEngine and PaperEngine wrap it."""

    def __init__(self, strategies: Dict[str, Any], broker: SimBroker,
                 handler: ExecutionHandler, step_ms: int) -> None:
        self.strategies = strategies
        self.broker = broker
        self.handler = handler
        self.step_ms = step_ms
        self.pending: Dict[str, Order] = {}
        self.orders: List[Order] = []   # full audit trail: signal -> order -> fill
        self.signals: List[Signal] = []
        self.unfilled_signals: List[Signal] = []
        self.rejected_orders: List[Dict[str, Any]] = []
        self.last_prices: Dict[str, float] = {}
        self.last_signals: Dict[str, Signal] = {}
        self.step_count = 0

    def step(self, ts: int, bars_at_ts: Dict[str, Bar],
             views: Dict[str, BarView], index: int) -> List[Signal]:
        self.broker.bar_index = index
        self.step_count = index + 1

        # 1) fill orders queued on the previous bar, at this bar's open
        for sym, order in list(self.pending.items()):
            bar = bars_at_ts.get(sym)
            if bar is None:
                continue  # keep queued until this symbol prints a candle
            before = len(self.broker.fills)
            self.handler.execute(order, bar, self.broker)
            if len(self.broker.fills) == before:
                self.rejected_orders.append({
                    "order": order.to_dict(), "ts": bar.open_time,
                    "reason": (self.handler.rejected[-1][1]
                               if getattr(self.handler, "rejected", None) else "rejected"),
                })
            del self.pending[sym]

        # 2) mark to market
        for sym, bar in bars_at_ts.items():
            self.last_prices[sym] = bar.c
        self.broker.mark(ts + self.step_ms - 1, dict(self.last_prices))
        equity_value = self.broker.equity_curve[-1].equity

        # 3) strategies observe only their clamped view
        emitted: List[Signal] = []
        for sym, view in views.items():
            sig = self.strategies[sym].on_bar(view)
            self.signals.append(sig)
            self.last_signals[sym] = sig
            emitted.append(sig)

            # 4) queue an order for the NEXT bar
            order = self.broker.make_order(sig, view.last().c, equity_value)
            if order is not None:
                self.orders.append(order)
                self.pending[sym] = order
            else:
                self.pending.pop(sym, None)
        return emitted

    def finish(self) -> None:
        """No future bar exists: last-bar orders must never be filled."""
        for sym in list(self.pending):
            del self.pending[sym]
            if sym in self.last_signals:
                self.unfilled_signals.append(self.last_signals[sym])

    def exposure_ratio(self) -> float:
        return self.broker.exposure_bars / self.step_count if self.step_count else 0.0
