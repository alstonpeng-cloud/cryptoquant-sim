"""Donchian breakout with ATR-based stop."""
from __future__ import annotations

from typing import Any, Dict

from ..core.models import FLAT, LONG, Bar, Signal
from ..data.base import BarView
from ..indicators import ATR, RollingWindow
from .base import Strategy, StrategyError


class AtrBreakoutStrategy(Strategy):
    """Enter on a close above the prior N-bar high; exit on lower channel or ATR stop."""

    name = "atr_breakout"
    default_params: Dict[str, Any] = {
        "entry_window": 24, "exit_window": 12, "atr_period": 14,
        "atr_stop_mult": 2.5, "weight": 0.95,
    }

    def validate_params(self) -> None:
        p = self.params
        for key in ("entry_window", "exit_window", "atr_period"):
            if not isinstance(p[key], int) or p[key] < 2:
                raise StrategyError(f"atr_breakout: {key} must be int >= 2")
        if p["atr_stop_mult"] <= 0 or not 0 < p["weight"] <= 1:
            raise StrategyError("atr_breakout: invalid stop multiplier / weight")

    def _setup(self) -> None:
        p = self.params
        self._hi = RollingWindow(p["entry_window"])
        self._lo = RollingWindow(p["exit_window"])
        self._atr = ATR(p["atr_period"])
        self._prior_high: float | None = None
        self._prior_low: float | None = None
        self._stop = 0.0
        self.warmup_bars = max(p["entry_window"], p["exit_window"], p["atr_period"]) + 5

    def _update(self, bar: Bar) -> None:
        # Important: channel uses the PRIOR window only. Including the current
        # bar would make "breakout" trivially true and is a subtle lookahead bug.
        self._prior_high = self._hi.highest if self._hi.warmed else None
        self._prior_low = self._lo.lowest if self._lo.warmed else None
        self._hi.update(bar.h)
        self._lo.update(bar.l)
        self._atr_val = self._atr.update(bar.h, bar.l, bar.c)

    def _signal(self, view: BarView) -> Signal:
        bar = view.last()
        if self._prior_high is None or self._prior_low is None or self._atr_val is None:
            return self._flat(bar, "channel warming")
        if self._state == FLAT:
            if bar.c > self._prior_high:
                self._state = LONG
                self._stop = bar.c - self.params["atr_stop_mult"] * self._atr_val
                return self._long(bar, self.params["weight"], "Donchian upside breakout")
            return self._flat(bar, "below channel high")
        if bar.c < self._prior_low:
            self._state = FLAT
            return self._flat(bar, "lower channel exit")
        if bar.c < self._stop:
            self._state = FLAT
            return self._flat(bar, "ATR stop")
        return self._long(bar, self.params["weight"], "hold breakout")
