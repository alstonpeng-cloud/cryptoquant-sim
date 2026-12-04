"""Bollinger band + RSI mean-reversion strategy."""
from __future__ import annotations

from typing import Any, Dict

from ..core.models import FLAT, LONG, Bar, Signal
from ..data.base import BarView
from ..indicators import RSI, RollingWindow
from .base import Strategy, StrategyError


class BbRsiReversionStrategy(Strategy):
    """Buy oversold touches of the lower band; exit at the mid band / RSI recovery."""

    name = "bb_rsi_reversion"
    default_params: Dict[str, Any] = {
        "period": 20, "k": 2.0, "rsi_period": 14,
        "rsi_oversold": 32.0, "rsi_exit": 55.0, "weight": 0.90,
    }

    def validate_params(self) -> None:
        p = self.params
        if not isinstance(p["period"], int) or p["period"] < 2:
            raise StrategyError("bb_rsi_reversion: period must be int >= 2")
        if not isinstance(p["rsi_period"], int) or p["rsi_period"] < 2:
            raise StrategyError("bb_rsi_reversion: rsi_period must be int >= 2")
        if p["k"] <= 0 or not 0 <= p["rsi_oversold"] < p["rsi_exit"] <= 100:
            raise StrategyError("bb_rsi_reversion: invalid band/RSI thresholds")
        if not 0 < p["weight"] <= 1:
            raise StrategyError("bb_rsi_reversion: weight must be in (0,1]")

    def _setup(self) -> None:
        p = self.params
        self._win = RollingWindow(p["period"])
        self._rsi = RSI(p["rsi_period"])
        self.warmup_bars = max(p["period"], p["rsi_period"]) + 10

    def _update(self, bar: Bar) -> None:
        self._win.update(bar.c)
        self._rsi_val = self._rsi.update(bar.c)

    def _signal(self, view: BarView) -> Signal:
        bar = view.last()
        if not self._win.warmed or self._rsi_val is None:
            return self._flat(bar, "indicators warming")
        m, s = self._win.mean, self._win.std
        lower, mid = m - self.params["k"] * s, m
        if self._state == FLAT:
            if bar.c <= lower and self._rsi_val < self.params["rsi_oversold"]:
                self._state = LONG
                return self._long(bar, self.params["weight"], "lower band + RSI oversold")
            return self._flat(bar, "wait for oversold")
        if bar.c >= mid or self._rsi_val >= self.params["rsi_exit"]:
            self._state = FLAT
            return self._flat(bar, "mean reverted / RSI recovered")
        return self._long(bar, self.params["weight"], "hold reversion")
