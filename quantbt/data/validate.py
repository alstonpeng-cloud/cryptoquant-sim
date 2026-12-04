"""Strict OHLCV data quality checks. Bad data is rejected, never silently fixed."""
from __future__ import annotations

from typing import Any, Dict, List

from ..core.models import Bar
from ..core.utils import align_floor, ms_to_utc_iso
from .base import DataFeedError


def validate_bars(bars: List[Bar], step_ms: int, symbol: str = "") -> Dict[str, Any]:
    """Validate a bar series. Raises DataFeedError on the first problem.

    Returns a provenance summary used in report metadata.
    """
    if not bars:
        raise DataFeedError(f"[{symbol}] empty bar series")
    prev_open = -1
    for i, b in enumerate(bars):
        where = f"[{symbol}] bar#{i} @ {ms_to_utc_iso(b.open_time)}"
        if not isinstance(b, Bar):
            raise DataFeedError(f"{where}: not a Bar instance")
        if b.symbol != symbol:
            raise DataFeedError(f"{where}: symbol mismatch {b.symbol!r} != {symbol!r}")
        for name in ("o", "h", "l", "c", "v"):
            val = getattr(b, name)
            if not isinstance(val, (int, float)) or val != val or val in (float("inf"), float("-inf")):
                raise DataFeedError(f"{where}: invalid {name}={val!r}")
        if min(b.o, b.h, b.l, b.c) <= 0:
            raise DataFeedError(f"{where}: OHLC must be positive")
        if b.v < 0:
            raise DataFeedError(f"{where}: negative volume")
        if b.h + 1e-9 < max(b.o, b.c) or b.l - 1e-9 > min(b.o, b.c) or b.h < b.l:
            raise DataFeedError(f"{where}: OHLC invariant broken (h={b.h}, l={b.l})")
        if b.open_time % step_ms != 0:
            raise DataFeedError(f"{where}: open_time not aligned to a full candle boundary")
        if b.close_time != b.open_time + step_ms - 1:
            raise DataFeedError(f"{where}: close_time != open_time + interval - 1")
        if b.open_time <= prev_open:
            raise DataFeedError(f"{where}: timestamps not strictly increasing / duplicated")
        prev_open = b.open_time
        if not b.is_closed:
            raise DataFeedError(f"{where}: unclosed candle must be dropped before use")
    return {
        "symbol": symbol,
        "count": len(bars),
        "start_ms": bars[0].open_time,
        "end_ms": bars[-1].open_time,
        "source": bars[0].source,
        "synthetic": bool(bars[0].synthetic),
    }


def align_series(bars: List[Bar], step_ms: int) -> List[Bar]:
    """Drop bars that are not aligned (used only by explicit repair calls)."""
    return [b for b in bars if align_floor(b.open_time, step_ms) == b.open_time]
