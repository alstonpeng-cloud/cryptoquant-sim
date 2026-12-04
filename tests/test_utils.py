"""Core utils / config tests."""
from __future__ import annotations

import unittest

from quantbt.core.config import ConfigError, load_config, validate_config
from quantbt.core.utils import (
    align_floor, bars_per_year, config_hash, interval_ms, ms_to_bj_iso,
    ms_to_utc_iso, parse_ts,
)


class TestUtils(unittest.TestCase):
    def test_interval_ms_known(self):
        self.assertEqual(interval_ms("15m"), 900_000)
        self.assertEqual(interval_ms("1h"), 3_600_000)

    def test_interval_ms_unknown(self):
        with self.assertRaises(ValueError):
            interval_ms("7m")

    def test_parse_ts_iso_and_epoch(self):
        self.assertEqual(parse_ts("2024-01-01T00:00:00Z"), 1_704_067_200_000)
        self.assertEqual(parse_ts(1_704_067_200), 1_704_067_200_000)
        self.assertEqual(parse_ts(1_704_067_200_000), 1_704_067_200_000)

    def test_parse_ts_compact(self):
        self.assertEqual(parse_ts("20240101"), 1_704_067_200_000)

    def test_align_floor(self):
        self.assertEqual(align_floor(1_704_067_200_000 + 123, 900_000),
                         1_704_067_200_000)

    def test_bj_is_8_hours_ahead(self):
        self.assertIn("08:00:00 UTC+8", ms_to_bj_iso(1_704_067_200_000))
        self.assertIn("00:00:00 UTC", ms_to_utc_iso(1_704_067_200_000))

    def test_bars_per_year_15m(self):
        self.assertAlmostEqual(bars_per_year(900_000), 35040.0, places=2)

    def test_config_hash_deterministic(self):
        self.assertEqual(config_hash({"a": 1, "b": [2, 3]}),
                         config_hash({"b": [2, 3], "a": 1}))


class TestConfig(unittest.TestCase):
    def test_defaults_valid(self):
        self.assertEqual(validate_config(load_config()), [])

    def test_bad_mode_rejected(self):
        with self.assertRaises(ConfigError):
            load_config(overrides={"run": {"mode": "live-trade"}})

    def test_bad_interval_rejected(self):
        with self.assertRaises(ConfigError):
            load_config(overrides={"run": {"interval": "2m"}})

    def test_csv_requires_path(self):
        with self.assertRaises(ConfigError):
            load_config(overrides={"data": {"source": "csv"}})

    def test_params_replaced_not_merged(self):
        cfg = load_config(overrides={"strategy": {
            "name": "bb_rsi_reversion",
            "params": {"period": 20, "k": 2.0, "rsi_period": 14,
                       "rsi_oversold": 32.0, "rsi_exit": 55.0, "weight": 0.9},
        }})
        self.assertNotIn("fast", cfg["strategy"]["params"])

    def test_config_hash_present(self):
        self.assertTrue(load_config().get("_hash"))


if __name__ == "__main__":
    unittest.main()
