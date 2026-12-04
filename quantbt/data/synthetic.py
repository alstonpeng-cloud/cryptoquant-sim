"""Deterministic SYNTHETIC bar generator.

*** IMPORTANT ***
These bars are NOT real BTC/ETH market data. They are generated for functional
verification, unit tests and offline demos only. Every bar carries
``synthetic=True`` and every report must display a prominent warning.
Never use synthetic results to draw investment conclusions.
"""
from __future__ import annotations

import math
import random
from typing import Any, Dict, List

from ..core.models import Bar
from ..core.utils import MS_PER_YEAR, align_floor, interval_ms, parse_ts
from .base import DataFeed, DataFeedError
from .validate import validate_bars

DEFAULT_ANCHOR_MS = parse_ts("2025-01-01T00:00:00Z")


class SyntheticFeed(DataFeed):
    """GBM + volatility clustering + occasional jumps, fully seeded & reproducible."""

    name = "synthetic"

    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        self.seed = int(cfg.get("seed", 42))
        self.n_bars = int(cfg.get("bars", 5000))
        self.overrides: Dict[str, Dict[str, Any]] = dict(cfg.get("symbol_overrides", {}) or {})

    def describe(self) -> str:
        return f"synthetic:seed={self.seed}"

    def load(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> List[Bar]:
        step = interval_ms(interval)
        anchor = start_ms if start_ms is not None else DEFAULT_ANCHOR_MS
        anchor = align_floor(anchor, step)
        if end_ms is not None and end_ms > anchor:
            n = min(self.n_bars, int((end_ms - anchor) // step) + 1)
        else:
            n = self.n_bars
        if n <= 0:
            raise DataFeedError("synthetic feed produced zero bars")

        ov = self.overrides.get(symbol, {})
        s0 = float(ov.get("start_price", self.cfg.get("start_price", 30000.0)))
        drift = float(ov.get("annual_drift", self.cfg.get("annual_drift", 0.10)))
        vol = float(ov.get("annual_vol", self.cfg.get("annual_vol", 0.55)))
        # per-symbol seed keeps multi-symbol series different but deterministic
        rng = random.Random(self.seed * 100_003 + sum(ord(ch) for ch in symbol))
        dt = step / MS_PER_YEAR
        scale = vol * math.sqrt(dt)
        mu = drift * dt
        ewma_vol = scale
        price = s0
        bars: List[Bar] = []
        for i in range(n):
            ot = anchor + i * step
            # GARCH-like volatility clustering
            ewma_vol = 0.94 * ewma_vol + 0.06 * scale * (0.6 + 1.4 * rng.random())
            shock = rng.gauss(0.0, ewma_vol)
            # mild mean reversion to the initial level keeps the series bounded
            revert = -0.0006 * math.log(max(price / s0, 1e-6))
            jump = 0.0
            if rng.random() < 0.0015:
                jump = rng.gauss(0.0, 4.0 * scale)
            ret = mu + shock + revert + jump
            ret = max(-0.25, min(0.25, ret))
            open_px = price * (1.0 + rng.gauss(0.0, scale * 0.08))
            close_px = max(1e-6, open_px * math.exp(ret))
            wick = abs(rng.gauss(0.0, scale * 0.55)) + abs(ret) * 0.35
            hi = max(open_px, close_px) * (1.0 + wick)
            lo = min(open_px, close_px) * (1.0 - wick)
            volume = 100.0 + 4000.0 * abs(ret) / max(scale, 1e-9) * 0.01 + rng.random() * 50.0
            bars.append(Bar(
                symbol=symbol, open_time=ot, close_time=ot + step - 1,
                o=round(open_px, 6), h=round(hi, 6), l=round(lo, 6), c=round(close_px, 6),
                v=round(volume, 6), is_closed=True,
                source=f"synthetic:seed={self.seed}", interval_ms=step, synthetic=True,
            ))
            price = close_px
        validate_bars(bars, step, symbol)
        return bars
