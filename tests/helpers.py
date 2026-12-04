"""Shared test fixtures."""
from __future__ import annotations

import random
from typing import Dict, List

from quantbt.core.models import Bar
from quantbt.data.base import DataFeed

START_MS = 1_704_067_200_000  # 2024-01-01T00:00:00Z, aligned to 15m
STEP_MS = 900_000


def make_bars(n: int = 200, symbol: str = "BTC/USDT", seed: int = 1,
              trend: float = 0.0, vol: float = 0.01,
              start: int = START_MS, step: int = STEP_MS,
              synthetic: bool = False) -> list:
    rng = random.Random(seed)
    px = 30000.0
    out = []
    for i in range(n):
        ot = start + i * step
        o = px
        c = max(1.0, o * (1.0 + trend + rng.gauss(0.0, vol)))
        h = max(o, c) * (1.0 + abs(rng.gauss(0.0, vol * 0.5)))
        l = min(o, c) * (1.0 - abs(rng.gauss(0.0, vol * 0.5)))
        out.append(Bar(symbol=symbol, open_time=ot, close_time=ot + step - 1,
                       o=o, h=h, l=l, c=c, v=100.0, is_closed=True,
                       source="test", interval_ms=step, synthetic=synthetic))
        px = c
    return out


def fixed_bars(prices, symbol="BTC/USDT", start=START_MS, step=STEP_MS) -> list:
    """Bars with exact OHLC for deterministic fill assertions."""
    out = []
    for i, p in enumerate(prices):
        ot = start + i * step
        out.append(Bar(symbol=symbol, open_time=ot, close_time=ot + step - 1,
                       o=p, h=p * 1.01, l=p * 0.99, c=p, v=100.0,
                       is_closed=True, source="test", interval_ms=step))
    return out


class InMemoryFeed(DataFeed):
    """Feed serving a pre-built series — used for backtest/paper parity tests."""

    name = "test:in-memory"

    def __init__(self, series: Dict[str, List[Bar]]) -> None:
        self.series = {s: list(b) for s, b in series.items()}

    def load(self, symbol, interval, start_ms, end_ms):
        bars = self.series.get(symbol, [])
        return [b for b in bars
                if (start_ms is None or b.open_time >= start_ms)
                and (end_ms is None or b.open_time <= end_ms)]


def signal_keys(signals) -> list:
    """Canonical signal fingerprint for PRD F-06 / F-14 comparisons."""
    return [(s.ts, s.symbol, s.direction, round(s.target_weight, 8),
             s.reason, s.strategy) for s in signals]
