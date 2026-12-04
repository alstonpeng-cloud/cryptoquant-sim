"""Strategy library tests (F-07 / AC-07)."""
from __future__ import annotations

import dataclasses
import unittest

from quantbt.core.models import FLAT, LONG, SHORT, Signal
from quantbt.engine.backtest import BacktestEngine
from quantbt.strategy import STRATEGIES, get_strategy, list_strategies
from quantbt.strategy.base import StrategyError
from tests.helpers import make_bars
from tests.test_engine import make_cfg


class TestRegistry(unittest.TestCase):
    def test_three_strategies_registered(self):
        # PRD F-07 requires AT LEAST three strategies. The old assertion
        # hard-coded an exact count and broke as soon as a new one was added.
        core = {"ema_trend", "bb_rsi_reversion", "atr_breakout"}
        self.assertTrue(core <= set(STRATEGIES))
        self.assertGreaterEqual(len(STRATEGIES), 3)
        self.assertIn("factor_combo", STRATEGIES)

    def test_catalogue_declares_warmup_and_params(self):
        cat = list_strategies()
        self.assertGreaterEqual(len(cat), 3)
        for item in cat:
            self.assertGreater(item["warmup_bars"], 0)
            self.assertTrue(item["defaults"])
            self.assertTrue(item["doc"])

    def test_unknown_strategy_rejected(self):
        with self.assertRaises(StrategyError):
            get_strategy("does_not_exist")

    def test_unknown_param_rejected(self):
        with self.assertRaises(StrategyError):
            get_strategy("ema_trend", {"no_such_param": 1})

    def test_invalid_param_range_rejected(self):
        with self.assertRaises(StrategyError):
            get_strategy("ema_trend", {"fast": 50, "slow": 10})


class TestStrategyBehaviour(unittest.TestCase):
    def test_each_strategy_produces_at_least_one_trade(self):
        for name, cls in STRATEGIES.items():
            with self.subTest(strategy=name):
                bars = make_bars(800, "BTC/USDT", seed=1,
                                 trend=0.0004, vol=0.006)
                cfg = make_cfg(["BTC/USDT"], name, dict(cls.default_params))
                res = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars}).run()
                self.assertGreater(len(res.trades), 0)
                self.assertGreater(len(res.fills), 0)

    def test_each_strategy_declares_warmup(self):
        for name in STRATEGIES:
            with self.subTest(strategy=name):
                st = get_strategy(name)
                self.assertIsInstance(st.warmup_bars, int)
                self.assertGreater(st.warmup_bars, 0)

    def test_signals_only_carry_target_position(self):
        fields = {f.name for f in dataclasses.fields(Signal)}
        self.assertNotIn("price", fields)
        self.assertNotIn("qty", fields)
        self.assertEqual(fields, {"ts", "symbol", "direction", "target_weight",
                                  "reason", "strategy", "confidence"})

    def test_signal_timestamps_are_bar_close_times(self):
        bars = make_bars(200, seed=3, trend=0.0003, vol=0.007)
        cfg = make_cfg(["BTC/USDT"], "atr_breakout")
        res = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars}).run()
        by_ot = {b.open_time: b for b in bars}
        for s in res.signals:
            bar = by_ot[s.ts - bars[0].interval_ms + 1]
            self.assertEqual(s.ts, bar.emit_ts)
            self.assertIn(s.direction, (LONG, SHORT, FLAT))
            self.assertGreaterEqual(s.target_weight, 0.0)
            self.assertLessEqual(s.target_weight, 1.0)
            self.assertEqual(s.strategy, "atr_breakout")


if __name__ == "__main__":
    unittest.main()
