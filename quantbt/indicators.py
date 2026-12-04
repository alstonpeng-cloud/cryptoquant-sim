"""Technical indicators — pure standard library, incremental + batch helpers.

Every incremental indicator only ever sees values that have already been
``update()``-ed, so an indicator cannot leak future information by construction.
Batch helpers exist for tests and reporting; they return ``None`` during warmup.
"""
from __future__ import annotations

import math
from collections import deque
from typing import Deque, List, Optional, Sequence


def sma_series(values: Sequence[float], period: int) -> List[Optional[float]]:
    _check_period(period)
    out: List[Optional[float]] = []
    total = 0.0
    for i, x in enumerate(values):
        total += x
        if i >= period:
            total -= values[i - period]
        out.append(total / period if i >= period - 1 else None)
    return out


def ema_series(values: Sequence[float], period: int) -> List[Optional[float]]:
    _check_period(period)
    eng = EMA(period)
    return [eng.update(x) for x in values]


def rsi_series(values: Sequence[float], period: int = 14) -> List[Optional[float]]:
    eng = RSI(period)
    return [eng.update(x) for x in values]


def roc_series(values: Sequence[float], period: int) -> List[Optional[float]]:
    _check_period(period)
    out: List[Optional[float]] = []
    for i, x in enumerate(values):
        if i < period or values[i - period] == 0:
            out.append(None)
        else:
            out.append((x / values[i - period] - 1.0) * 100.0)
    return out


def bollinger_series(values: Sequence[float], period: int = 20, k: float = 2.0):
    win = RollingWindow(period)
    up, mid, low = [], [], []
    for x in values:
        win.update(x)
        if not win.warmed:
            up.append(None); mid.append(None); low.append(None)
        else:
            m, s = win.mean, win.std
            up.append(m + k * s); mid.append(m); low.append(m - k * s)
    return up, mid, low


def _check_period(period: int) -> None:
    if not isinstance(period, int) or period < 1:
        raise ValueError("period must be a positive int")


class EMA:
    """Exponential moving average, SMA-seeded (standard TA definition)."""

    def __init__(self, period: int) -> None:
        _check_period(period)
        self.period = period
        self.k = 2.0 / (period + 1.0)
        self._n = 0
        self._seed = 0.0
        self.value: Optional[float] = None

    @property
    def warmed(self) -> bool:
        return self._n >= self.period

    def update(self, x: float) -> Optional[float]:
        self._n += 1
        if self._n < self.period:
            self._seed += x
            return None
        if self._n == self.period:
            self._seed += x
            self.value = self._seed / self.period
        else:
            self.value = x * self.k + self.value * (1.0 - self.k)
        return self.value


class RSI:
    """Wilder's RSI."""

    def __init__(self, period: int = 14) -> None:
        _check_period(period)
        self.period = period
        self._n = 0
        self._prev: Optional[float] = None
        self._gain = 0.0
        self._loss = 0.0
        self.value: Optional[float] = None

    @property
    def warmed(self) -> bool:
        return self._n >= self.period + 1

    def update(self, x: float) -> Optional[float]:
        if self._prev is None:
            self._prev = x
            return None
        delta = x - self._prev
        self._prev = x
        gain, loss = max(delta, 0.0), max(-delta, 0.0)
        self._n += 1
        if self._n <= self.period:
            self._gain += gain
            self._loss += loss
            if self._n == self.period:
                self._gain /= self.period
                self._loss /= self.period
                self.value = self._rsi()
            return self.value
        self._gain = (self._gain * (self.period - 1) + gain) / self.period
        self._loss = (self._loss * (self.period - 1) + loss) / self.period
        self.value = self._rsi()
        return self.value

    def _rsi(self) -> float:
        if self._loss == 0:
            return 100.0 if self._gain > 0 else 50.0
        rs = self._gain / self._loss
        return 100.0 - 100.0 / (1.0 + rs)


class ATR:
    """Wilder's Average True Range. Feed each bar's (high, low, close)."""

    def __init__(self, period: int = 14) -> None:
        _check_period(period)
        self.period = period
        self._prev_close: Optional[float] = None
        self._n = 0
        self._sum = 0.0
        self.value: Optional[float] = None

    @property
    def warmed(self) -> bool:
        return self._n >= self.period

    def update(self, high: float, low: float, close: float) -> Optional[float]:
        if self._prev_close is None:
            self._prev_close = close
            return None
        tr = max(high - low, abs(high - self._prev_close), abs(low - self._prev_close))
        self._prev_close = close
        self._n += 1
        if self._n < self.period:
            self._sum += tr
            return None
        if self._n == self.period:
            self._sum += tr
            self.value = self._sum / self.period
        else:
            self.value = (self.value * (self.period - 1) + tr) / self.period
        return self.value


class ADX:
    """Wilder's ADX (with +DI/-DI). Feed (high, low, close) per bar."""

    def __init__(self, period: int = 14) -> None:
        _check_period(period)
        self.period = period
        self._prev: Optional[tuple] = None
        self._n = 0
        self._tr = 0.0
        self._pdm = 0.0
        self._mdm = 0.0
        self._str = 0.0
        self._spdm = 0.0
        self._smdm = 0.0
        self._dx_sum = 0.0
        self._dx_n = 0
        self.value: Optional[float] = None
        self.plus_di: Optional[float] = None
        self.minus_di: Optional[float] = None

    @property
    def warmed(self) -> bool:
        return self._n >= self.period and self._dx_n >= self.period

    def update(self, high: float, low: float, close: float) -> Optional[float]:
        if self._prev is None:
            self._prev = (high, low, close)
            return None
        ph, pl, pc = self._prev
        self._prev = (high, low, close)
        tr = max(high - low, abs(high - pc), abs(low - pc))
        up, dn = high - ph, pl - low
        pdm = up if (up > dn and up > 0) else 0.0
        mdm = dn if (dn > up and dn > 0) else 0.0
        self._n += 1
        if self._n <= self.period:
            self._tr += tr; self._pdm += pdm; self._mdm += mdm
            if self._n == self.period:
                self._str, self._spdm, self._smdm = self._tr, self._pdm, self._mdm
            return None
        self._str = self._str - self._str / self.period + tr
        self._spdm = self._spdm - self._spdm / self.period + pdm
        self._smdm = self._smdm - self._smdm / self.period + mdm
        if self._str <= 0:
            return self.value
        self.plus_di = 100.0 * self._spdm / self._str
        self.minus_di = 100.0 * self._smdm / self._str
        denom = self.plus_di + self.minus_di
        dx = 100.0 * abs(self.plus_di - self.minus_di) / denom if denom > 0 else 0.0
        self._dx_n += 1
        if self._dx_n <= self.period:
            self._dx_sum += dx
            if self._dx_n == self.period:
                self.value = self._dx_sum / self.period
        else:
            self.value = (self.value * (self.period - 1) + dx) / self.period
        return self.value


class RollingWindow:
    """Fixed-size window with O(1) incremental mean / std / extremes."""

    def __init__(self, size: int) -> None:
        _check_period(size)
        self.size = size
        self._d: Deque[float] = deque(maxlen=size)
        self._sum = 0.0
        self._sq = 0.0

    def update(self, x: float) -> None:
        if len(self._d) == self.size:
            old = self._d[0]
            self._sum -= old
            self._sq -= old * old
        self._d.append(x)
        self._sum += x
        self._sq += x * x

    @property
    def warmed(self) -> bool:
        return len(self._d) >= self.size

    @property
    def mean(self) -> float:
        return self._sum / len(self._d) if self._d else 0.0

    @property
    def std(self) -> float:
        if not self._d:
            return 0.0
        var = max(0.0, self._sq / len(self._d) - self.mean ** 2)
        return math.sqrt(var)

    @property
    def highest(self) -> float:
        return max(self._d) if self._d else 0.0

    @property
    def lowest(self) -> float:
        return min(self._d) if self._d else 0.0

    def __len__(self) -> int:
        return len(self._d)
