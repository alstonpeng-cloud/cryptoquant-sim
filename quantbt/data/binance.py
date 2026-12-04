"""Read-only public market data feed (no API key, no signing, GET only).

Only hosts that officially serve *public market data* are allowed:
  https://data-api.binance.vision  (Binance market-data-only REST domain)
  https://api.binance.com          (public market endpoints)
See docs/RESEARCH.md for the official references.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from ..core.models import Bar
from ..core.utils import interval_ms
from .base import DataFeed, DataFeedError
from .validate import validate_bars

ALLOWED_HOSTS = frozenset({"data-api.binance.vision", "api.binance.com"})
ALLOWED_PATHS = frozenset({
    "/api/v3/klines", "/api/v3/time", "/api/v3/ping",
    "/api/v3/exchangeInfo", "/api/v3/ticker/price", "/api/v3/uiKlines",
})


class ReadOnlyHTTP:
    """A deliberately crippled HTTP client: GET only, host+path allow-listed."""

    def __init__(self, timeout: int = 10, max_retries: int = 3) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.request_count = 0

    def get(self, host: str, path: str, params: Dict[str, Any]) -> Any:
        if host not in ALLOWED_HOSTS:
            raise DataFeedError(f"network policy: host {host!r} is not a public market-data host")
        if path not in ALLOWED_PATHS:
            raise DataFeedError(f"network policy: path {path!r} is not a read-only market-data path")
        url = "https://" + host + path + "?" + urllib.parse.urlencode(params)
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
            try:
                self.request_count += 1
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read().decode("utf-8")
                return json.loads(body)
            except Exception as exc:  # noqa: BLE001 - network failures are expected & retried
                last_exc = exc
                code = getattr(exc, "code", None)
                wait = int(getattr(exc, "headers", {}).get("Retry-After", 2 ** attempt) or 2 ** attempt) if code == 429 else 2 ** attempt
                if attempt + 1 < self.max_retries:
                    time.sleep(min(wait, 8))
        raise DataFeedError(f"public market-data request failed after {self.max_retries} tries: {last_exc}")


def to_exchange_symbol(symbol: str) -> str:
    return symbol.replace("/", "").replace("-", "").upper()


class BinancePublicFeed(DataFeed):
    """Fetch closed OHLCV candles from Binance's public klines endpoint."""

    name = "binance"

    def __init__(self, cfg: Dict[str, Any]) -> None:
        online = cfg.get("online", {}) or {}
        self.host = str(online.get("host", "data-api.binance.vision"))
        self.path = str(online.get("path", "/api/v3/klines"))
        self.http = ReadOnlyHTTP(int(online.get("timeout", 10)), int(online.get("max_retries", 3)))
        self.fetched_at_ms = 0

    def describe(self) -> str:
        return f"binance:{self.host}"

    def load(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> List[Bar]:
        step = interval_ms(interval)
        exc_sym = to_exchange_symbol(symbol)
        now_ms = int(time.time() * 1000)
        cursor = start_ms if start_ms is not None else now_ms - 1000 * step
        stop = end_ms if end_ms is not None else now_ms
        self.fetched_at_ms = now_ms
        out: List[Bar] = []
        seen = set()
        # hard cap to protect against a malformed range
        for _ in range(200):
            if cursor > stop:
                break
            raw = self.http.get(self.host, self.path, {
                "symbol": exc_sym, "interval": interval,
                "startTime": cursor, "endTime": stop, "limit": 1000, "timeZone": "0",
            })
            if not isinstance(raw, list) or not raw:
                break
            batch_last = cursor
            for k in raw:
                if not isinstance(k, list) or len(k) < 6:
                    raise DataFeedError("unexpected klines payload shape")
                ot, ct = int(k[0]), int(k[6]) if len(k) > 6 else int(k[0]) + step - 1
                batch_last = max(batch_last, ot)
                if ot in seen:
                    continue
                if ct >= now_ms:      # still-forming candle -> must be dropped
                    continue
                seen.add(ot)
                out.append(Bar(
                    symbol=symbol, open_time=ot, close_time=ct,
                    o=float(k[1]), h=float(k[2]), l=float(k[3]), c=float(k[4]), v=float(k[5]),
                    is_closed=True, source=f"binance:{self.host}@{now_ms}", interval_ms=step,
                    synthetic=False,
                ))
            if len(raw) < 1000:
                break
            nxt = batch_last + step
            if nxt <= cursor:
                break
            cursor = nxt
        out.sort(key=lambda b: b.open_time)
        if not out:
            raise DataFeedError(f"no closed candles returned for {symbol} {interval}")
        validate_bars(out, step, symbol)
        return out
