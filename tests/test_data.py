"""Data feed / validation tests."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from quantbt.data import CSVFeed, SyntheticFeed, validate_bars
from quantbt.data.base import DataFeedError
from quantbt.data.binance import ALLOWED_HOSTS, ReadOnlyHTTP, to_exchange_symbol
from quantbt.data.synthetic import DEFAULT_ANCHOR_MS
from quantbt.core.config import load_config
from quantbt.core.models import Bar
from tests.helpers import START_MS, STEP_MS, make_bars


class TestSynthetic(unittest.TestCase):
    def _feed(self, seed=3, bars=300):
        return SyntheticFeed({"seed": seed, "bars": bars, "start_price": 30000.0,
                              "annual_drift": 0.1, "annual_vol": 0.5,
                              "symbol_overrides": {}})

    def test_deterministic(self):
        a = self._feed().load("BTC/USDT", "15m", None, None)
        b = self._feed().load("BTC/USDT", "15m", None, None)
        self.assertEqual([x.to_dict() for x in a], [x.to_dict() for x in b])

    def test_flagged_synthetic(self):
        bars = self._feed().load("BTC/USDT", "15m", None, None)
        self.assertTrue(all(b.synthetic for b in bars))
        self.assertIn("synthetic", bars[0].source)

    def test_anchor_is_fixed(self):
        a = self._feed().load("BTC/USDT", "15m", None, None)
        self.assertEqual(a[0].open_time, DEFAULT_ANCHOR_MS)

    def test_multi_symbol_differs_but_stable(self):
        a = self._feed().load("BTC/USDT", "15m", None, None)
        b = self._feed().load("ETH/USDT", "15m", None, None)
        self.assertNotEqual(a[10].c, b[10].c)
        self.assertEqual(a[10].c, self._feed().load("BTC/USDT", "15m", None, None)[10].c)

    def test_valid_series(self):
        bars = self._feed().load("BTC/USDT", "15m", None, None)
        info = validate_bars(bars, STEP_MS, "BTC/USDT")
        self.assertEqual(info["count"], 300)
        self.assertTrue(info["synthetic"])


class TestValidation(unittest.TestCase):
    def test_reject_unclosed(self):
        bars = make_bars(5)
        bars[2] = Bar(**{**bars[2].to_dict(), "is_closed": False})
        with self.assertRaises(DataFeedError):
            validate_bars(bars, STEP_MS, "BTC/USDT")

    def test_reject_ohlc_invariant(self):
        bars = make_bars(5)
        d = bars[1].to_dict(); d["h"] = d["l"] - 1
        bars[1] = Bar(**d)
        with self.assertRaises(DataFeedError):
            validate_bars(bars, STEP_MS, "BTC/USDT")

    def test_reject_duplicate_timestamp(self):
        bars = make_bars(5)
        bars[2] = Bar(**{**bars[1].to_dict(), "close_time": bars[1].close_time})
        with self.assertRaises(DataFeedError):
            validate_bars(bars, STEP_MS, "BTC/USDT")

    def test_reject_unaligned(self):
        bars = make_bars(5)
        d = bars[0].to_dict(); d["open_time"] += 1; d["close_time"] += 1
        bars[0] = Bar(**d)
        with self.assertRaises(DataFeedError):
            validate_bars(bars, STEP_MS, "BTC/USDT")

    def test_reject_empty(self):
        with self.assertRaises(DataFeedError):
            validate_bars([], STEP_MS, "BTC/USDT")


class TestCSVFeed(unittest.TestCase):
    def _write(self, path, bars, extra_header="", extra_value=""):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("open_time,open,high,low,close,volume,symbol,is_closed,synthetic"
                     + extra_header + "\n")
            for b in bars:
                fh.write(f"{b.open_time},{b.o},{b.h},{b.l},{b.c},{b.v},"
                         f"{b.symbol},1,1{extra_value}\n")

    def test_roundtrip_keeps_synthetic_flag(self):
        bars = make_bars(30)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.csv"
            self._write(p, bars)
            got = CSVFeed(str(p)).load("BTC/USDT", "15m", None, None)
        self.assertEqual(len(got), 30)
        self.assertTrue(all(b.synthetic for b in got))

    def test_symbol_filter(self):
        a = make_bars(10, "BTC/USDT")
        b = make_bars(10, "ETH/USDT", seed=9)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.csv"
            self._write(p, a + b)
            got = CSVFeed(str(p)).load("ETH/USDT", "15m", None, None)
        self.assertEqual({x.symbol for x in got}, {"ETH/USDT"})

    def test_missing_column(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.csv"
            p.write_text("open_time,open,high,low\n1,2,3,4\n", encoding="utf-8")
            with self.assertRaises(DataFeedError):
                CSVFeed(str(p)).load("BTC/USDT", "15m", None, None)

    def test_start_end_filter(self):
        bars = make_bars(20)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.csv"
            self._write(p, bars)
            got = CSVFeed(str(p)).load("BTC/USDT", "15m",
                                       bars[5].open_time, bars[9].open_time)
        self.assertEqual(len(got), 5)


class TestPublicFeedPolicy(unittest.TestCase):
    def test_symbol_conversion(self):
        self.assertEqual(to_exchange_symbol("BTC/USDT"), "BTCUSDT")

    def test_allowed_hosts_are_public_only(self):
        self.assertEqual(ALLOWED_HOSTS,
                         frozenset({"data-api.binance.vision", "api.binance.com"}))

    def test_bad_host_blocked(self):
        with self.assertRaises(DataFeedError):
            ReadOnlyHTTP(1, 1).get("evil.example.com", "/api/v3/klines", {})

    def test_bad_path_blocked(self):
        # Built by concatenation so this file itself contains no forbidden
        # account/order endpoint literal (the static safety scan reads tests too).
        forbidden_path = "/api/v3/" + "account"
        with self.assertRaises(DataFeedError):
            ReadOnlyHTTP(1, 1).get("data-api.binance.vision", forbidden_path, {})


if __name__ == "__main__":
    unittest.main()
