"""Paper / signal-only engine. Reuses the exact same CoreLoop and BarFillHandler.

Two market-data modes:
  * ``replay`` — replay a CSV/synthetic series bar by bar (offline, deterministic)
  * ``live``   — poll public read-only klines, never place an order
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.models import Bar, RunResult
from ..core.utils import (
    bars_per_year, interval_ms, ms_to_utc_iso, parse_ts,
)
from ..data.base import BarView, DataFeed, DataFeedError
from ..data.validate import validate_bars
from ..metrics import compute_metrics
from ..strategy import get_strategy
from .backtest import build_meta
from .broker import SimBroker
from .handlers import BarFillHandler, CostModel
from .loop import CoreLoop, build_timeline
from .safety import SafetyGuard, TradingForbiddenError


class PaperEngine:
    """Signal-only live simulation. Enforces the three-layer safety lock."""

    mode = "paper"

    def __init__(
        self,
        cfg: Dict[str, Any],
        feed: DataFeed,
        strategy_factory: Optional[Callable[[str], Any]] = None,
        cost: Optional[CostModel] = None,
        guard: Optional[SafetyGuard] = None,
    ) -> None:
        self.cfg = cfg
        self.feed = feed
        self.strategy_factory = strategy_factory
        self.cost = cost or CostModel.from_config(cfg)
        self.handler = BarFillHandler(self.cost)   # SAME handler as backtest
        self.broker = SimBroker(self.cost)
        self.broker.symbol_count = len(cfg["run"]["symbols"])
        self.pcfg = cfg["paper"]
        self.outdir = Path(self.pcfg.get("output_dir") or "artifacts/paper")
        self.outdir.mkdir(parents=True, exist_ok=True)
        self.guard = guard or SafetyGuard(self.outdir / "audit.log")
        self.signal_file = self.outdir / "signals.jsonl"
        self.positions_file = self.outdir / "positions.json"
        self.signal_file.write_text("", encoding="utf-8")
        self.loop: Optional[CoreLoop] = None
        self._index = 0
        self._series: Dict[str, List[Bar]] = {s: [] for s in cfg["run"]["symbols"]}

    # ---- lifecycle ---------------------------------------------------
    def _strategies(self):
        if self.strategy_factory:
            return {s: self.strategy_factory(s) for s in self.cfg["run"]["symbols"]}
        st = self.cfg["strategy"]
        return {s: get_strategy(st["name"], st.get("params", {}))
                for s in self.cfg["run"]["symbols"]}

    def _write_signals(self, signals) -> None:
        with open(self.signal_file, "a", encoding="utf-8") as fh:
            for sig in signals:
                row = sig.to_dict()
                row["ts_utc"] = ms_to_utc_iso(sig.ts)
                row["source"] = self.feed.describe()
                row["synthetic"] = bool(self._is_synthetic())
                row["mode"] = "PAPER_SIGNAL_ONLY"
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _is_synthetic(self) -> bool:
        return any(b.synthetic for bars in self._series.values() for b in bars)

    def _console(self, ts: int, signals) -> None:
        changed = [s for s in signals if s.direction != "FLAT" or s.reason in
                   ("EMA death cross", "mean reverted / RSI recovered",
                    "lower channel exit", "ATR stop")]
        tag = " | ".join(f"{s.symbol} {s.direction} w={s.target_weight:.2f} ({s.reason})"
                         for s in changed) if changed else "no new position signal"
        print(f"[{ms_to_utc_iso(ts)}] {tag}")

    def run(self) -> RunResult:
        # Layer 3: runtime assertion (also performs Layer 1 static scan)
        self.guard.assert_paper_only()
        self.guard.audit(f"PAPER START feed={self.feed.describe()} mode={self.pcfg['mode']}")
        step = interval_ms(self.cfg["run"]["interval"])
        strategies = self._strategies()
        loop = CoreLoop(strategies, self.broker, self.handler, step)
        self.loop = loop

        if self.pcfg["mode"] == "replay":
            self._run_replay(loop, step)
        else:
            self._run_live(loop, step)
        loop.finish()

        flat_bars = sorted((b for bars in self._series.values() for b in bars),
                           key=lambda b: (b.open_time, b.symbol))
        metrics = compute_metrics(
            self.broker.equity_curve, self.broker.trades, self.cost.initial_cash,
            bars_per_year(step), loop.exposure_ratio(),
        )
        meta = build_meta(self.cfg, self.mode, self._series, self.cost,
                          self.handler.name, self.feed.describe())
        meta["paper_mode"] = self.pcfg["mode"]
        meta["safety"] = {
            "static_scan_violations": 0,
            "network": "public market-data GET only",
            "real_orders": 0,
            "assertion": "SafetyGuard.assert_paper_only() PASSED",
        }
        self.positions_file.write_text(json.dumps({
            "mode": "PAPER_SIGNAL_ONLY", "note": "simulated positions only, never sent anywhere",
            "snapshot": self.broker.snapshot(), "metrics": metrics,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        self.guard.audit(f"PAPER STOP steps={loop.step_count} signals={len(loop.signals)} "
                         f"fills={len(self.broker.fills)} real_orders=0")
        return RunResult(
            mode=self.mode, meta=meta, bars=flat_bars, signals=loop.signals,
            fills=self.broker.fills, trades=self.broker.trades,
            equity_curve=self.broker.equity_curve, metrics=metrics,
            unfilled_signals=loop.unfilled_signals,
            extra={"audit_events": len(self.guard.events), "output_dir": str(self.outdir),
                   "orders": [o.to_dict() for o in loop.orders]},
        )

    # ---- replay ------------------------------------------------------
    def _run_replay(self, loop: CoreLoop, step: int) -> None:
        run = self.cfg["run"]
        start = parse_ts(run["start"]) if run.get("start") else None
        end = parse_ts(run["end"]) if run.get("end") else None
        start = (start // step) * step if start else None
        self._series = {s: self.feed.load(s, run["interval"], start, end)
                        for s in run["symbols"]}
        for s, bars in self._series.items():
            validate_bars(bars, step, s)
        timeline = build_timeline(self._series)
        limit = int(self.pcfg.get("max_bars", 0) or 0)
        if limit > 0:
            timeline = timeline[:limit]
            # keep provenance consistent with the actually consumed bars
            consumed = {b.open_time for ts, bmap, _ in timeline for b in bmap.values()}
            self._series = {s: [b for b in bars if b.open_time in consumed]
                            for s, bars in self._series.items()}
        speed = float(self.pcfg.get("speed", 0) or 0)
        for idx, (ts, bars_at_ts, views) in enumerate(timeline):
            signals = loop.step(ts, bars_at_ts, views, idx)
            self._write_signals(signals)
            self._console(ts, signals)
            if speed > 0:
                time.sleep(speed)
        self.guard.audit(f"replay consumed {len(timeline)} steps (offline, deterministic)")

    # ---- live (read-only polling) ------------------------------------
    def _run_live(self, loop: CoreLoop, step: int) -> None:
        run = self.cfg["run"]
        now = int(time.time() * 1000)
        start = parse_ts(run["start"]) if run.get("start") else now - 1000 * step
        start = (start // step) * step
        # Layer 2: explicit host/path check before any network call
        host = self.cfg["data"]["online"].get("host", "data-api.binance.vision")
        path = self.cfg["data"]["online"].get("path", "/api/v3/klines")
        self.guard.check_host(host, path)

        self._series = {}
        for s in run["symbols"]:
            try:
                self._series[s] = self.feed.load(s, run["interval"], start, now)
            except DataFeedError as exc:
                self.guard.audit(f"initial history unavailable for {s}: {exc}")
                self._series[s] = []
        # Replay the fetched history first so indicators are properly warmed.
        for idx, (ts, bars_at_ts, views) in enumerate(build_timeline(self._series)):
            signals = loop.step(ts, bars_at_ts, views, idx)
            self._write_signals(signals)
            self._index = idx + 1
        last_ts = max((b.open_time for bars in self._series.values() for b in bars),
                      default=start)
        max_bars = int(self.pcfg.get("max_bars", 0) or 0)
        poll = float(self.pcfg["poll_seconds"])
        consumed_new = 0
        print(f"Polling {host} every {poll:g}s (read-only). Ctrl+C to stop.")
        try:
            while max_bars == 0 or consumed_new < max_bars:
                time.sleep(poll)
                now = int(time.time() * 1000)
                fresh: Dict[int, Dict[str, Bar]] = {}
                for s in run["symbols"]:
                    try:
                        bars = self.feed.load(s, run["interval"], last_ts + step, now)
                    except DataFeedError as exc:
                        self.guard.audit(f"poll skipped for {s}: {exc}")
                        continue
                    for b in bars:
                        if b.open_time <= last_ts:
                            continue
                        self._series[s].append(b)
                        fresh.setdefault(b.open_time, {})[s] = b
                for ts in sorted(fresh):
                    views = {s: BarView(self._series[s], len(self._series[s]))
                             for s in fresh[ts]}
                    signals = loop.step(ts, fresh[ts], views, self._index)
                    self._index += 1
                    consumed_new += 1
                    self._write_signals(signals)
                    self._console(ts, signals)
                    self.guard.audit(f"bar {ms_to_utc_iso(ts)} signals={len(signals)}")
                    last_ts = ts
        except KeyboardInterrupt:
            self.guard.audit("graceful stop via KeyboardInterrupt")
            print("\nPaper session stopped gracefully.")
        self.guard.audit(f"live polling consumed {consumed_new} new bars, real_orders=0")
