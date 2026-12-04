"""Strategy base class. Warmup and visibility are enforced here, not in subclasses."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List

from ..core.models import FLAT, LONG, SHORT, Bar, Signal
from ..data.base import BarView


class StrategyError(ValueError):
    pass


class Strategy(ABC):
    """Subclasses implement ``_update`` (feed one bar) and ``_signal`` (decide).

    ``on_bar`` is intentionally owned by the base class: it appends only the
    *currently visible* bar, feeds indicators, and refuses to emit anything but
    FLAT during the declared warmup period (Jesse-style warmup). A subclass
    cannot accidentally read future data because it only ever receives
    ``BarView`` whose upper bound is the current bar.
    """

    name = "base"
    default_params: Dict[str, Any] = {}
    warmup_bars = 0

    def __init__(self, params: Dict[str, Any] | None = None) -> None:
        self.params: Dict[str, Any] = dict(self.default_params)
        if params:
            unknown = set(params) - set(self.default_params)
            if unknown:
                raise StrategyError(
                    f"{self.name}: unknown params {sorted(unknown)}; "
                    f"allowed: {sorted(self.default_params)}"
                )
            self.params.update(params)
        self.validate_params()
        self.reset()

    def validate_params(self) -> None:
        """Override for parameter-range checks."""
        return None

    def reset(self) -> None:
        self._bars: List[Bar] = []
        self._n = 0
        self._state = FLAT
        self._setup()

    @abstractmethod
    def _setup(self) -> None:
        """Create incremental indicator state."""

    @abstractmethod
    def _update(self, bar: Bar) -> None:
        """Feed exactly one already-visible bar into indicators."""

    @abstractmethod
    def _signal(self, view: BarView) -> Signal:
        """Produce the target-position signal for the current bar."""

    def on_bar(self, view: BarView) -> Signal:
        bar = view.last()
        self._bars.append(bar)
        self._n += 1
        self._update(bar)
        if self._n < self.warmup_bars:
            return self._flat(bar, "warmup")
        return self._signal(view)

    # ---- helpers -----------------------------------------------------
    def _flat(self, bar: Bar, reason: str = "") -> Signal:
        return Signal(ts=bar.emit_ts, symbol=bar.symbol, direction=FLAT,
                      target_weight=0.0, reason=reason, strategy=self.name)

    def _long(self, bar: Bar, weight: float, reason: str) -> Signal:
        return Signal(ts=bar.emit_ts, symbol=bar.symbol, direction=LONG,
                      target_weight=max(0.0, min(1.0, weight)), reason=reason,
                      strategy=self.name)

    def _short(self, bar: Bar, weight: float, reason: str) -> Signal:
        return Signal(ts=bar.emit_ts, symbol=bar.symbol, direction=SHORT,
                      target_weight=max(0.0, min(1.0, weight)), reason=reason,
                      strategy=self.name)

    @property
    def state(self) -> str:
        return self._state
