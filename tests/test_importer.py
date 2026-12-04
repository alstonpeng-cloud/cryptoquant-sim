"""Tests for the official-archive importer (timestamp units are a real trap)."""
from __future__ import annotations

import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "import_binance_archive", ROOT / "scripts" / "import_binance_archive.py")
mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mod)


def fake_archive():
    """A realistic monthly zip whose timestamps are MICROSECONDS."""
    lines = []
    base = 1_735_689_600_000_000
    step = 900_000_000
    for i in range(3):
        ot = base + i * step
        ct = ot + step - 1
        lines.append(",".join([
            str(ot), "100.00", "101.00", "99.00", "100.50", "10.0",
            str(ct), "1000.0", "5", "4.0", "400.0", "0",
        ]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("BTCUSDT-15m-2025-01.csv", "\n".join(lines))
    blob = buf.getvalue()
    checksum = hashlib.sha256(blob).hexdigest() + "  BTCUSDT-15m-2025-01.zip\n"
    return blob, checksum.encode("utf-8")


class TestToMillis(unittest.TestCase):

    def test_microseconds(self):
        self.assertEqual(mod.to_millis(1_735_689_600_000_000), 1_735_689_600_000)

    def test_milliseconds(self):
        self.assertEqual(mod.to_millis(1_735_689_600_000), 1_735_689_600_000)

    def test_seconds(self):
        self.assertEqual(mod.to_millis(1_735_689_600), 1_735_689_600_000)

    def test_nanoseconds(self):
        self.assertEqual(mod.to_millis(1_735_689_600_000_000_000), 1_735_689_600_000)

    def test_microseconds_close_time_lands_in_the_past(self):
        # The exact failure that once produced 0 imported rows: a raw us
        # close_time compared against now_ms looks like an unfinished candle.
        self.assertLess(mod.to_millis(1_735_690_499_999_999), 1_800_000_000_000)


class TestHelpers(unittest.TestCase):

    def test_month_range_single(self):
        self.assertEqual(mod.month_range("2025-01"), ["2025-01"])

    def test_month_range_cross_year(self):
        self.assertEqual(mod.month_range("2024-11:2025-02"),
                         ["2024-11", "2024-12", "2025-01", "2025-02"])

    def test_pair_from_exchange(self):
        self.assertEqual(mod.pair_from_exchange("BTCUSDT"), "BTC/USDT")
        self.assertEqual(mod.pair_from_exchange("ETHUSDT"), "ETH/USDT")

    def test_checksum_accepts_and_rejects(self):
        blob, text = fake_archive()
        self.assertEqual(mod.verify_checksum(blob, text.decode(), "x"),
                         hashlib.sha256(blob).hexdigest())
        with self.assertRaises(RuntimeError):
            mod.verify_checksum(blob, "0" * 64 + "  x.zip", "x")


class TestEndToEndImport(unittest.TestCase):

    def test_microsecond_archive_converts_to_millisecond_csv(self):
        blob, checksum = fake_archive()
        original = mod._get
        mod._get = lambda url, timeout=30: (checksum if url.endswith(".CHECKSUM") else blob)
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "real" / "BTCUSDT_15m.csv"
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = mod.main(["--symbol", "BTCUSDT", "--interval", "15m",
                                   "--months", "2025-01", "--out", str(out)])
                self.assertEqual(rc, 0)
                with out.open(encoding="utf-8", newline="") as fh:
                    rows = list(csv.DictReader(fh))
                self.assertEqual(len(rows), 3)
                self.assertEqual(rows[0]["open_time"], "1735689600000")
                self.assertEqual(rows[0]["close_time"], "1735690499999")
                self.assertEqual(rows[0]["symbol"], "BTC/USDT")
                self.assertEqual(rows[0]["synthetic"], "0")
                self.assertEqual(rows[0]["is_closed"], "1")
                manifest = json.loads(out.with_suffix(".manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["timestamp_units_detected"], ["us"])
                self.assertEqual(manifest["rejected_rows"], 0)
                self.assertEqual(manifest["missing_bars_estimated"], 0)
                self.assertEqual(manifest["rows"], 3)
        finally:
            mod._get = original


if __name__ == "__main__":
    unittest.main()
