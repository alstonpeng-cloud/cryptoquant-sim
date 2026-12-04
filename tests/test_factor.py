"""Composable factor strategy: registry, tunability, lookahead safety."""
from __future__ import annotations

import unittest

from quantbt.engine import BacktestEngine
from quantbt.strategy import (STRATEGIES, factor_catalogue, get_strategy,
                              list_strategies)
from quantbt.strategy.base import StrategyError
from tests.helpers import STEP_MS, make_bars
from tests.test_engine import make_cfg


def run(params, n=800, seed=1):
    b = make_bars(n, "BTC/USDT", seed=seed, trend=0.0004, vol=0.006)
    cfg = make_cfg(["BTC/USDT"], "factor_combo", params)
    return BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": b}).run()


DEFAULT = dict(STRATEGIES["factor_combo"].default_params)


class TestFactorCatalogue(unittest.TestCase):

    def test_at_least_six_factors(self):
        self.assertGreaterEqual(len(factor_catalogue()), 6)

    def test_catalogue_is_machine_readable(self):
        for f in factor_catalogue():
            self.assertIn("name", f)
            self.assertIn("label", f)
            self.assertIsInstance(f["defaults"], dict)
            self.assertTrue(f["defaults"])

    def test_registry_exposes_schema_for_every_strategy(self):
        for item in list_strategies():
            self.assertIn("param_schema", item)
            self.assertGreater(item["warmup_bars"], 0)
        fc = next(x for x in list_strategies() if x["name"] == "factor_combo")
        self.assertEqual(fc["param_schema"]["factors"]["type"], "factor_list")
        self.assertIn("factor_catalogue", fc)

    def test_default_combo_trades(self):
        r = run(DEFAULT)
        self.assertGreater(len(r.fills), 0)
        self.assertGreater(len(r.trades), 0)


class TestFactorTunability(unittest.TestCase):

    def _sig(self, params):
        r = run(params)
        return len(r.fills), round(r.metrics["total_return"], 6)

    def test_different_factor_sets_change_results(self):
        a = self._sig({**DEFAULT, "factors": ["ema_trend"]})
        b = self._sig({**DEFAULT, "factors": ["rsi_reversion", "bollinger"]})
        self.assertNotEqual(a, b)

    def test_coefficients_change_results(self):
        a = self._sig({**DEFAULT, "entry_threshold": 0.1})
        b = self._sig({**DEFAULT, "entry_threshold": 0.8})
        self.assertNotEqual(a, b)

    def test_combination_rule_changes_results(self):
        a = self._sig({**DEFAULT, "rule": "weighted"})
        b = self._sig({**DEFAULT, "rule": "vote"})
        self.assertNotEqual(a, b)

    def test_per_factor_params_are_applied(self):
        a = self._sig({**DEFAULT, "factors": ["rsi_reversion"],
                       "factor_params": {"rsi_reversion": {"period": 7}}})
        b = self._sig({**DEFAULT, "factors": ["rsi_reversion"],
                       "factor_params": {"rsi_reversion": {"period": 28}}})
        self.assertNotEqual(a, b)

    def test_all_six_factors_run_without_error(self):
        names = [f["name"] for f in factor_catalogue()]
        r = run({**DEFAULT, "factors": names})
        self.assertGreater(len(r.signals), 0)


class TestFactorValidation(unittest.TestCase):

    def test_rejects_empty_or_unknown_factor(self):
        for p in ({"factors": []}, {"factors": ["nope"]},
                  {"factors": ["ema_trend", "ema_trend"]}):
            with self.subTest(p=p), self.assertRaises(StrategyError):
                get_strategy("factor_combo", {**DEFAULT, **p})

    def test_rejects_bad_thresholds_and_rules(self):
        for p in ({"entry_threshold": 0}, {"exit_threshold": 0.9},
                  {"rule": "magic"}, {"weight": 1.5}):
            with self.subTest(p=p), self.assertRaises(StrategyError):
                get_strategy("factor_combo", {**DEFAULT, **p})

    def test_rejects_unknown_factor_params(self):
        with self.assertRaises(StrategyError):
            get_strategy("factor_combo", {**DEFAULT,
                                         "factor_params": {"ema_trend": {"nope": 1}}})

    def test_rejects_invalid_factor_period(self):
        with self.assertRaises(StrategyError):
            get_strategy("factor_combo", {**DEFAULT, "factors": ["ema_trend"],
                                         "factor_params": {"ema_trend": {"fast": 99, "slow": 3}}})


class TestFactorLookahead(unittest.TestCase):

    def test_truncate_replay_signal_prefix_identical(self):
        bars = make_bars(600, "BTC/USDT", seed=5, trend=0.0002, vol=0.008)
        cfg = make_cfg(["BTC/USDT"], "factor_combo", DEFAULT)
        full = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars}).run()
        cut = 350
        trunc = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars[:cut]}).run()
        key = lambda s: (s.ts, s.symbol, s.direction, round(s.target_weight, 8), s.reason)
        limit = trunc.signals[-1].ts
        prefix = [key(s) for s in full.signals if s.ts <= limit]
        self.assertEqual(prefix, [key(s) for s in trunc.signals])

    def test_no_fill_before_warmup(self):
        bars = make_bars(600, "BTC/USDT", seed=7, trend=0.0002, vol=0.008)
        cfg = make_cfg(["BTC/USDT"], "factor_combo", DEFAULT)
        r = BacktestEngine(cfg, bars_by_symbol={"BTC/USDT": bars}).run()
        warm = get_strategy("factor_combo", DEFAULT).warmup_bars
        self.assertTrue(all(f.ts >= bars[min(warm, len(bars) - 1)].open_time
                            for f in r.fills))


if __name__ == "__main__":
    unittest.main()
