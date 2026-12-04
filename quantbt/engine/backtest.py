"""Historical backtest engine."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from ..core.models import Bar, RunResult, Signal
from ..core.utils import (
    bars_per_year, interval_ms, ms_to_bj_iso, ms_to_utc_iso, parse_ts,
)
from ..data import build_feed
from ..data.base import DataFeed
from ..data.validate import validate_bars
from ..metrics import compute_metrics
from ..strategy import get_strategy
from .broker import SimBroker
from .handlers import BarFillHandler, CostModel
from .loop import CoreLoop, build_timeline


class BacktestEngine:
    """Event-driven, bar-close decision / next-open fill backtester."""

    mode = "backtest"

    def __init__(
        self,
        cfg: Dict[str, Any],
        feed: Optional[DataFeed] = None,
        bars_by_symbol: Optional[Dict[str, List[Bar]]] = None,
        strategy_factory: Optional[Callable[[str], Any]] = None,
        cost: Optional[CostModel] = None,
    ) -> None:
        self.cfg = cfg
        self.feed = feed
        self.bars_by_symbol = bars_by_symbol
        self.strategy_factory = strategy_factory
        self.cost = cost or CostModel.from_config(cfg)
        self.handler = BarFillHandler(self.cost)
        self.broker = SimBroker(self.cost)
        self.loop: Optional[CoreLoop] = None

    def _load(self) -> Dict[str, List[Bar]]:
        if self.bars_by_symbol is not None:
            return self.bars_by_symbol
        # A config is self-contained: callers should not have to know how to
        # build a feed just to run one backtest.
        if self.feed is None:
            self.feed = build_feed(self.cfg)
        run = self.cfg["run"]
        step = interval_ms(run["interval"])
        start = parse_ts(run["start"]) if run.get("start") else None
        end = parse_ts(run["end"]) if run.get("end") else None
        start = (start // step) * step if start else None
        out = {}
        for sym in run["symbols"]:
            bars = self.feed.load(sym, run["interval"], start, end)
            validate_bars(bars, step, sym)
            out[sym] = bars
        return out

    def _make_strategies(self, symbols) -> Dict[str, Any]:
        if self.strategy_factory:
            return {s: self.strategy_factory(s) for s in symbols}
        st = self.cfg["strategy"]
        return {s: get_strategy(st["name"], st.get("params", {})) for s in symbols}

    def run(self) -> RunResult:
        step = interval_ms(self.cfg["run"]["interval"])
        series = self._load()
        self.broker.symbol_count = len(series)
        strategies = self._make_strategies(list(series))
        loop = CoreLoop(strategies, self.broker, self.handler, step)
        self.loop = loop
        for idx, (ts, bars_at_ts, views) in enumerate(build_timeline(series)):
            loop.step(ts, bars_at_ts, views, idx)
        loop.finish()

        flat_bars = sorted((b for bars in series.values() for b in bars),
                           key=lambda b: (b.open_time, b.symbol))
        metrics = compute_metrics(
            self.broker.equity_curve, self.broker.trades, self.cost.initial_cash,
            bars_per_year(step), loop.exposure_ratio(),
        )
        provenance = [validate_bars(series[s], step, s) for s in series]
        meta = build_meta(self.cfg, self.mode, series, self.cost, self.handler.name,
                          self.feed.describe() if self.feed else "in-memory")
        meta["provenance"] = provenance
        meta["rejected_orders"] = len(loop.rejected_orders)
        return RunResult(
            mode=self.mode, meta=meta, bars=flat_bars, signals=loop.signals,
            fills=self.broker.fills, trades=self.broker.trades,
            equity_curve=self.broker.equity_curve, metrics=metrics,
            unfilled_signals=loop.unfilled_signals,
            extra={
                "rejected_orders": loop.rejected_orders,
                "orders": [o.to_dict() for o in loop.orders],
                "broker_snapshot": self.broker.snapshot(),
                "strategy_states": {s: st.state for s, st in strategies.items()},
            },
        )


def build_meta(cfg: Dict[str, Any], mode: str, series: Dict[str, List[Bar]],
               cost: CostModel, handler_name: str, feed_desc: str) -> Dict[str, Any]:
    """Provenance metadata shared by both modes (PRD N-05)."""
    all_bars = [b for bars in series.values() for b in bars]
    start = min((b.open_time for b in all_bars), default=0)
    end = max((b.open_time for b in all_bars), default=0)
    synthetic = any(b.synthetic for b in all_bars)
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config_hash": cfg.get("_hash", ""),
        "mode": mode,
        "engine_version": "1.0.0",
        "symbols": list(series),
        "interval": cfg["run"]["interval"],
        "data_source": feed_desc,
        "data_is_synthetic": synthetic,
        "data_warning": (
            "SYNTHETIC DATA — generated for functional verification only, "
            "NOT real BTC/ETH market history. Do not use for investment conclusions."
            if synthetic else "Data supplied by user CSV or public read-only market endpoint."
        ),
        "start_utc": ms_to_utc_iso(start), "end_utc": ms_to_utc_iso(end),
        "start_beijing": ms_to_bj_iso(start), "end_beijing": ms_to_bj_iso(end),
        "bar_count": len(all_bars),
        "fill_model": handler_name,
        "fidelity": "BAR_APPROX",
        "fidelity_note": (
            "Bar-level next-open approximation. 15m is intraday medium frequency, "
            "NOT HFT; no L2 book, queue position or latency model."
        ),
        "cost_assumption": {
            "fee_taker_bps": cost.fee_taker_bps,
            "slippage_bps": cost.slippage_bps,
            "min_notional": cost.min_notional,
            "fill_price": cost.fill_price,
            "position_sizing": cost.position_sizing,
            "rebalance_threshold_bps": cost.rebalance_threshold_bps,
            "max_position_weight": cost.max_position_weight,
            "initial_cash": cost.initial_cash,
            "note": "Research assumptions, not actual exchange fees; recalibrate before live use.",
        },
        "strategy": {"name": cfg["strategy"]["name"], "params": cfg["strategy"].get("params", {})},
    }
