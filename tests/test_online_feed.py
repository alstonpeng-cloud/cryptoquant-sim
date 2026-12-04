"""Public read-only klines feed tests, fully offline via an injected transport (F-01)."""
from __future__ import annotations

import time
import unittest

from quantbt.core.config import load_config
from quantbt.data.binance import BinancePublicFeed
from quantbt.data.validate import validate_bars
from tests.helpers import START_MS, STEP_MS


class FakePublicHTTP:
    """Stand-in for the GET-only transport; returns exchange-shaped klines."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def get(self, host, path, params):
        self.calls.append((host, path, dict(params)))
        return self.rows


def kline_rows(n=5, start=START_MS):
    out = []
    px = 30000.0
    for i in range(n):
        ot = start + i * STEP_MS
        ct = ot + STEP_MS - 1
        out.append([ot, px, px * 1.01, px * 0.99, px + 1.0,
                    12.5, ct, "0", 3, "0", "0", "0"])
        px += 1.0
    return out


class TestOnlineFeed(unittest.TestCase):
    def _feed(self, rows):
        cfg = load_config()["data"]
        feed = BinancePublicFeed(cfg)
        feed.http = FakePublicHTTP(rows)
        return feed

    def test_parses_and_validates_public_klines(self):
        rows = kline_rows(5)
        bars = self._feed(rows).load("BTC/USDT", "15m", START_MS,
                                     START_MS + 5 * STEP_MS)
        self.assertEqual(len(bars), 5)
        self.assertTrue(all(b.is_closed for b in bars))
        self.assertFalse(any(b.synthetic for b in bars))
        self.assertTrue(all(b.source.startswith("binance:") for b in bars))
        self.assertEqual(validate_bars(bars, STEP_MS, "BTC/USDT")["count"], 5)

    def test_request_is_get_only_public_endpoint(self):
        feed = self._feed(kline_rows(3))
        feed.load("BTC/USDT", "15m", START_MS, START_MS + 3 * STEP_MS)
        host, path, params = feed.http.calls[0]
        self.assertEqual(host, "data-api.binance.vision")
        self.assertEqual(path, "/api/v3/klines")
        self.assertEqual(params["symbol"], "BTCUSDT")
        self.assertEqual(params["interval"], "15m")
        self.assertNotIn("signature", params)

    def test_still_forming_candle_is_dropped(self):
        rows = kline_rows(3)
        now = int(time.time() * 1000)
        # last candle closes in the future -> must not enter the series
        future_ot = now + 10 * STEP_MS
        rows[-1] = [future_ot, 30000.0, 30100.0, 29900.0, 30010.0,
                    10.0, future_ot + STEP_MS - 1]
        feed = self._feed(rows)
        feed.load("BTC/USDT", "15m", START_MS, now)
        self.assertEqual(len(feed.http.calls), 1)

    def test_malformed_payload_rejected(self):
        from quantbt.data.base import DataFeedError
        feed = self._feed([["not-a-kline"]])
        with self.assertRaises(DataFeedError):
            feed.load("BTC/USDT", "15m", START_MS, START_MS + STEP_MS)

    def test_describe_records_public_host(self):
        self.assertIn("data-api.binance.vision", self._feed([]).describe())


if __name__ == "__main__":
    unittest.main()
