"""Time, interval and hashing helpers. Pure standard library."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Union

INTERVAL_MS: Dict[str, int] = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "6h": 21_600_000,
    "8h": 28_800_000,
    "12h": 43_200_000,
    "1d": 86_400_000,
}

BJ_TZ = timezone(timedelta(hours=8))
UTC = timezone.utc
MS_PER_YEAR = 365 * 24 * 60 * 60 * 1000  # crypto trades 365 days a year


class TimeParseError(ValueError):
    pass


def interval_ms(interval: str) -> int:
    key = str(interval).strip().lower()
    if key not in INTERVAL_MS:
        raise TimeParseError(
            f"unsupported interval {interval!r}; allowed: {', '.join(INTERVAL_MS)}"
        )
    return INTERVAL_MS[key]


def parse_ts(value: Union[int, float, str, None]) -> int:
    """Parse a timestamp into UTC epoch **milliseconds**.

    Accepts: epoch seconds/ms (int, float or numeric string), ISO-8601
    (``Z`` suffix or ``+00:00``), ``YYYY-MM-DD HH:MM:SS``, ``YYYYMMDD``
    and ``YYYYMMDDTHHMM``. Naive inputs are interpreted as UTC.
    """
    if value is None:
        raise TimeParseError("timestamp is None")
    if isinstance(value, bool):
        raise TimeParseError("bool is not a timestamp")
    if isinstance(value, (int, float)):
        v = float(value)
        return int(v * 1000 if abs(v) < 1e11 else v)
    s = str(value).strip()
    if not s:
        raise TimeParseError("empty timestamp")
    # Compact calendar dates (YYYYMMDD / YYYYMMDDHHMM / YYYYMMDDHHMMSS) are
    # calendar dates, NOT epoch seconds. Check them before the numeric branch,
    # otherwise "20240101" would be read as 1970-08-23.
    if s.isdigit() and len(s) in (8, 12, 14):
        fmt = {8: "%Y%m%d", 12: "%Y%m%d%H%M", 14: "%Y%m%d%H%M%S"}[len(s)]
        try:
            dt = datetime.strptime(s, fmt).replace(tzinfo=UTC)
            return int(dt.timestamp() * 1000)
        except ValueError as exc:
            raise TimeParseError(f"invalid compact date: {value!r}") from exc
    if s.lstrip("-").isdigit():
        v = float(s)
        return int(v * 1000 if abs(v) < 1e11 else v)
    iso = s.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        dt = None
    if dt is None:
        for fmt in ("%Y%m%d", "%Y%m%dT%H%M", "%Y%m%dT%H%M%S", "%Y/%m/%d", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        raise TimeParseError(f"cannot parse timestamp: {value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def ms_to_utc_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def ms_to_bj_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=BJ_TZ).strftime("%Y-%m-%d %H:%M:%S UTC+8")


def align_floor(ts_ms: int, step_ms: int) -> int:
    """Align a UTC timestamp down to a full candle boundary."""
    return (ts_ms // step_ms) * step_ms


def bars_per_year(step_ms: int) -> float:
    return MS_PER_YEAR / step_ms


def config_hash(cfg: Dict[str, Any]) -> str:
    payload = json.dumps(cfg, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def clamp(x: float, lo: float, hi: float) -> float:
    if lo > hi:
        lo, hi = hi, lo
    return max(lo, min(hi, x))


def safe_div(a: float, b: float, default: float = 0.0) -> float:
    return a / b if b else default
