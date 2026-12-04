"""EMA trend-following strategy with optional ADX regime filter."""
from __future__ import annotations

from typing import Any, Dict

from ..core.models import FLAT, LONG, Bar, Signal
from ..data.base import BarView
from ..indicators import ADX, EMA
from .base import Strategy, StrategyError


class EmaTrendStrategy(Strategy):
    """Golden cross enters long, death cross flattens; ADX filters chop."""

    name = "ema_trend"
    default_params: Dict[str, Any] = {
        "fast": 12, "slow": 48, "use_adx_filter": True,
        "adx_min": 20.0, "weight": 0.95,
    }

    def validate_params(self) -> None:
        p = self.params
        if not isinstance(p["fast"], int) or not isinstance(p["slow"], int):
            raise StrategyError("ema_trend: fast/slow must be ints")
        if p["fast"] < 1 or p["slow"] <= p["fast"]:
            raise StrategyError("ema_trend: require 1 <= fast < slow")
        if p["adx_min"] < 0 or not 0 < p["weight"] <= 1:
            raise StrategyError("ema_trend: invalid adx_min / weight")

    def _setup(self) -> None:
        p = self.params
        self._fast = EMA(p["fast"])
        self._slow = EMA(p["slow"])
        self._adx = ADX(14)
        self._prev: float | None = None
        self.warmup_bars = p["slow"] + 20

    def _update(self, bar: Bar) -> None:
        f = self._fast.update(bar.c)
        s = self._slow.update(bar.c)
        self._adx.update(bar.h, bar.l, bar.c)
        self._f, self._s = f, s
        self._diff = (f - s) if (f is not None and s is not None) else None

    def _signal(self, view: BarView) -> Signal:
        bar = view.last()
        diff = self._diff
        if diff is None or self._prev is None:
            self._prev = diff
            return self._flat(bar, "indicators warming")
        golden = self._prev <= 0 < diff
        death = self._prev >= 0 > diff
        self._prev = diff
        adx_ok = (not self.params["use_adx_filter"]) or (
            self._adx.value is not None and self._adx.value >= self.params["adx_min"]
        )
        if golden and adx_ok and self._state == FLAT:
            self._state = LONG
            return self._long(bar, self.params["weight"], "EMA golden cross (ADX confirmed)")
        if death and self._state == LONG:
            self._state = FLAT
            return self._flat(bar, "EMA death cross")
        if self._state == LONG:
            return self._long(bar, self.params["weight"], "hold trend")
        return self._flat(bar, "no trend")
