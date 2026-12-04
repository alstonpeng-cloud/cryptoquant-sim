"""CSV OHLCV feed."""
from __future__ import annotations

import csv
import time
from pathlib import Path
from typing import Dict, List, Optional

from ..core.models import Bar
from ..core.utils import interval_ms, parse_ts
from .base import DataFeed, DataFeedError
from .validate import validate_bars

_TS_KEYS = ("open_time", "timestamp", "time", "date", "open_time_ms", "datetime", "ts")
_OHLCV = {
    "o": ("o", "open"),
    "h": ("h", "high"),
    "l": ("l", "low"),
    "c": ("c", "close"),
    "v": ("v", "volume", "vol"),
}


def _pick(row: Dict[str, str], keys, label: str, idx: int, optional: bool = False) -> Optional[str]:
    low = {k.lower().strip(): v for k, v in row.items()}
    for k in keys:
        if k in low and low[k] not in (None, ""):
            return low[k]
    if optional:
        return None
    raise DataFeedError(f"CSV row {idx}: missing '{label}' column (have {list(row)})")


class CSVFeed(DataFeed):
    """Reads standard OHLCV CSV. Times may be epoch ms/s or ISO-8601 (UTC)."""

    name = "csv"

    def __init__(self, path: str, symbol_filter: bool = True) -> None:
        self.path = str(Path(path))
        self.symbol_filter = symbol_filter
        if not Path(self.path).exists():
            raise DataFeedError(f"CSV file not found: {self.path}")

    def describe(self) -> str:
        return f"csv:{self.path}"

    def load(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> List[Bar]:
        step = interval_ms(interval)
        out: List[Bar] = []
        now_ms = int(time.time() * 1000)
        with open(self.path, "r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise DataFeedError(f"CSV has no header: {self.path}")
            for i, row in enumerate(reader, start=2):
                row_sym = _pick(row, ("symbol", "pair", "ticker"), "symbol", i, optional=True)
                if self.symbol_filter and row_sym and row_sym.strip() != symbol:
                    continue
                try:
                    ot = parse_ts(_pick(row, _TS_KEYS, "open_time", i))
                    o = float(_pick(row, _OHLCV["o"], "open", i))
                    h = float(_pick(row, _OHLCV["h"], "high", i))
                    l = float(_pick(row, _OHLCV["l"], "low", i))
                    c = float(_pick(row, _OHLCV["c"], "close", i))
                    v = float(_pick(row, _OHLCV["v"], "volume", i))
                except (ValueError, TypeError) as exc:
                    raise DataFeedError(f"CSV row {i}: {exc}") from exc
                ct_raw = _pick(row, ("close_time", "close_time_ms"), "close_time", i, optional=True)
                ct = parse_ts(ct_raw) if ct_raw else ot + step - 1
                closed_raw = _pick(row, ("is_closed", "closed"), "is_closed", i, optional=True)
                if closed_raw is not None:
                    is_closed = str(closed_raw).strip().lower() in ("1", "true", "yes", "y")
                else:
                    is_closed = ct < now_ms
                if not is_closed:
                    continue  # never trade on an unfinished candle
                # A generated sample CSV carries synthetic=1; keep the flag so it
                # can never be mistaken for real market history after re-import.
                syn_raw = _pick(row, ("synthetic", "is_synthetic"), "synthetic", i, optional=True)
                is_synthetic = bool(syn_raw) and str(syn_raw).strip().lower() in ("1", "true", "yes", "y")
                if start_ms is not None and ot < start_ms:
                    continue
                if end_ms is not None and ot > end_ms:
                    continue
                out.append(Bar(
                    symbol=symbol, open_time=ot, close_time=ct,
                    o=o, h=h, l=l, c=c, v=v, is_closed=True,
                    source=f"csv:{self.path}", interval_ms=step, synthetic=is_synthetic,
                ))
        out.sort(key=lambda b: b.open_time)
        validate_bars(out, step, symbol)
        return out
