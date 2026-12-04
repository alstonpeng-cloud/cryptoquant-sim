"""Three-layer safety lock tests (F-10 / AC-10 / N-04)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from quantbt.data.binance import ALLOWED_HOSTS, ALLOWED_PATHS
from quantbt.engine.safety import (
    BANNER, SafetyGuard, TradingForbiddenError, guard_network, scan_file, scan_repo,
)


class TestStaticScan(unittest.TestCase):
    def test_repository_has_zero_order_placing_code_paths(self):
        self.assertEqual(scan_repo(), [])

    def test_clean_file_passes(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "clean.py"
            p.write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
            self.assertEqual(scan_file(p), [])

    def test_detects_forbidden_trading_sdk_and_call(self):
        # Concatenated so this test module itself stays free of forbidden literals.
        src = ("import ccxt\n"
               "client = ccxt.binance()\n"
               "client." + "create" + "_order(symbol='BTC/USDT')\n")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.py"
            p.write_text(src, encoding="utf-8")
            found = scan_file(p)
        self.assertGreaterEqual(len(found), 2)
        self.assertTrue(any("trading SDK" in x for x in found))
        self.assertTrue(any("forbidden trading call" in x for x in found))

    def test_detects_non_get_request(self):
        src = ("import urllib.request\n"
               "urllib.request.Request('https://example.invalid/x', method='POST')\n")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "post.py"
            p.write_text(src, encoding="utf-8")
            found = scan_file(p)
        self.assertTrue(any("non-GET" in x for x in found))

    def test_detects_secret_env_read(self):
        src = "import os\nos.getenv('BINANCEAPIKEY')\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "secret.py"
            p.write_text(src, encoding="utf-8")
            found = scan_file(p)
        self.assertTrue(any("secret-like" in x for x in found))


class TestNetworkPolicy(unittest.TestCase):
    def test_allowlist_is_public_market_data_only(self):
        self.assertEqual(ALLOWED_HOSTS,
                         frozenset({"data-api.binance.vision", "api.binance.com"}))
        self.assertIn("/api/v3/klines", ALLOWED_PATHS)
        self.assertNotIn("/api/v3/" + "account", ALLOWED_PATHS)

    def test_post_is_forbidden(self):
        with self.assertRaises(TradingForbiddenError):
            guard_network("data-api.binance.vision", "/api/v3/klines", "POST")

    def test_unknown_host_forbidden(self):
        with self.assertRaises(TradingForbiddenError):
            guard_network("somewhere.else", "/api/v3/klines")

    def test_unknown_path_forbidden(self):
        with self.assertRaises(TradingForbiddenError):
            guard_network("data-api.binance.vision", "/api/v3/" + "account")

    def test_public_get_allowed(self):
        self.assertIsNone(guard_network("data-api.binance.vision", "/api/v3/klines"))


class TestRuntimeGuard(unittest.TestCase):
    def test_banner_is_single_and_unambiguous(self):
        self.assertEqual(BANNER.count("MODE = PAPER"), 1)
        self.assertIn("NO REAL ORDERS", BANNER)
        self.assertIn("SIGNAL-ONLY", BANNER)

    def test_assert_paper_only_passes_and_audits(self):
        with tempfile.TemporaryDirectory() as td:
            audit = Path(td) / "audit.log"
            guard = SafetyGuard(audit, verbose=False)
            self.assertEqual(guard.assert_paper_only(), [])
            text = audit.read_text(encoding="utf-8")
            self.assertIn("static safety scan", text)
            self.assertIn("zero real orders", text)
            guard.check_host("data-api.binance.vision", "/api/v3/klines")
            self.assertIn("network GET", audit.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(guard.events), 4)

    def test_error_type_is_runtime_error(self):
        self.assertTrue(issubclass(TradingForbiddenError, RuntimeError))


if __name__ == "__main__":
    unittest.main()
