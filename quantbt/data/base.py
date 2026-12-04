"""DataFeed abstraction and the structural visibility guard."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Sequence

from ..core.models import Bar


class DataFeedError(RuntimeError):
    pass


class VisibilityError(RuntimeError):
    """Raised when a strategy tries to read a bar that is not yet emitted."""


class DataFeed(ABC):
    """vn.py-style unified interface for historical / live / synthetic data."""

    name = "base"

    @abstractmethod
    def load(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> List[Bar]:
        """Return closed bars sorted by open_time ascending (UTC ms)."""
        raise NotImplementedError

    def describe(self) -> str:
        return self.name


class BarView(Sequence):
    """A *physically clamped* window over the bar list.

    freqtrade uses ``DataProvider._set_dataframe_max_index`` to slice what
    callbacks can see. We do the same without copying: any access beyond
    ``end`` raises ``VisibilityError``, so lookahead is impossible even by
    accident. O(1) construction, no O(n^2) slicing in the hot loop.
    """

    __slots__ = ("_bars", "_end")

    def __init__(self, bars: List[Bar], end: int) -> None:
        self._bars = bars
        self._end = max(0, min(end, len(bars)))

    def __len__(self) -> int:
        return self._end

    def _resolve(self, idx: int) -> int:
        i = idx if idx >= 0 else self._end + idx
        if i < 0 or i >= self._end:
            raise VisibilityError(
                f"lookahead blocked: index {idx} outside visible window [0, {self._end})"
            )
        return i

    def __getitem__(self, item):
        if isinstance(item, slice):
            start, stop, step = item.indices(self._end)
            return [self._bars[i] for i in range(start, stop, step)]
        return self._bars[self._resolve(item)]

    def last(self) -> Bar:
        if self._end == 0:
            raise VisibilityError("no visible bars")
        return self._bars[self._end - 1]

    def closes(self, n: int | None = None) -> List[float]:
        start = 0 if n is None else max(0, self._end - n)
        return [b.c for b in self._bars[start:self._end]]

    def highs(self, n: int | None = None) -> List[float]:
        start = 0 if n is None else max(0, self._end - n)
        return [b.h for b in self._bars[start:self._end]]

    def lows(self, n: int | None = None) -> List[float]:
        start = 0 if n is None else max(0, self._end - n)
        return [b.l for b in self._bars[start:self._end]]

    def tail(self, n: int) -> List[Bar]:
        return self._bars[max(0, self._end - n):self._end]

    @property
    def end(self) -> int:
        return self._end
