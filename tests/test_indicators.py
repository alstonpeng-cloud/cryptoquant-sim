"""Indicator tests."""
from __future__ import annotations

import unittest

from quantbt.indicators import (
    ADX, ATR, EMA, RSI, RollingWindow, bollinger_series, ema_series,
    rsi_series, sma_series,
)
from tests.helpers import make_bars


class TestIndicators(unittest.TestCase):
    def test_ema_on_constant_series(self):
        vals = ema_series([10.0] * 50, 10)
        self.assertIsNone(vals[8])
        self.assertAlmostEqual(vals[-1], 10.0, places=9)

    def test_ema_responds_to_trend(self):
        vals = ema_series([float(i) for i in range(1, 101)], 10)
        self.assertLess(vals[-1], 100.0)
        self.assertGreater(vals[-1], 90.0)

    def test_sma_warmup_is_none(self):
        vals = sma_series([1.0, 2.0, 3.0, 4.0], 3)
        self.assertEqual(vals[:2], [None, None])
        self.assertAlmostEqual(vals[2], 2.0)

    def test_rsi_uptrend_high_downtrend_low(self):
        up = rsi_series([100.0 + i for i in range(60)], 14)[-1]
        dn = rsi_series([160.0 - i for i in range(60)], 14)[-1]
        self.assertGreater(up, 70.0)
        self.assertLess(dn, 30.0)

    def test_rsi_warmup_none(self):
        vals = rsi_series([1.0, 2.0, 3.0], 14)
        self.assertTrue(all(v is None for v in vals))

    def test_atr_positive_and_warmed(self):
        bars = make_bars(60)
        a = ATR(14)
        vals = [a.update(b.h, b.l, b.c) for b in bars]
        self.assertIsNotNone(vals[-1])
        self.assertGreater(vals[-1], 0.0)

    def test_adx_bounded(self):
        bars = make_bars(200, trend=0.002, vol=0.004)
        a = ADX(14)
        vals = [a.update(b.h, b.l, b.c) for b in bars]
        self.assertIsNotNone(vals[-1])
        self.assertTrue(0.0 <= vals[-1] <= 100.0)

    def test_rolling_window_mean_std(self):
        w = RollingWindow(3)
        for x in (1.0, 2.0, 3.0, 4.0):
            w.update(x)
        self.assertTrue(w.warmed)
        self.assertAlmostEqual(w.mean, 3.0)
        self.assertGreater(w.std, 0.0)
        self.assertEqual(w.highest, 4.0)
        self.assertEqual(w.lowest, 2.0)

    def test_bollinger_ordering(self):
        up, mid, low = bollinger_series([float(i % 7) + 10 for i in range(60)], 20, 2.0)
        self.assertIsNotNone(up[-1])
        self.assertGreater(up[-1], mid[-1])
        self.assertGreater(mid[-1], low[-1])

    def test_ema_rejects_bad_period(self):
        with self.assertRaises(ValueError):
            EMA(0)
        with self.assertRaises(ValueError):
            RSI(0)


if __name__ == "__main__":
    unittest.main()
