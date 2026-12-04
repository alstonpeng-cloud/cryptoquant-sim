"""Research tools tests (F-08 / F-16 / F-17 / AC-08)."""
from __future__ import annotations

import unittest

from quantbt.core.config import load_config
from quantbt.engine.walkforward import (
    cost_stress, param_grid_search, run_walkforward, split_folds,
)
from tests.helpers import make_bars


class TestFoldSplitting(unittest.TestCase):
    def test_purge_and_embargo_are_applied(self):
        folds = split_folds(1000, 400, 200, purge_bars=20, embargo_bars=10)
        self.assertGreaterEqual(len(folds), 2)
        for f in folds:
            self.assertEqual(f["train_effective_end"], f["train_end"] - 20)
            self.assertEqual(f["oos_start"], f["train_end"] + 10)
            self.assertGreater(f["oos_start"], f["train_effective_end"])
            self.assertLessEqual(f["oos_end"], 1000)
            self.assertEqual(f["purge_bars"], 20)
            self.assertEqual(f["embargo_bars"], 10)

    def test_no_oos_train_overlap(self):
        folds = split_folds(900, 300, 150, purge_bars=5, embargo_bars=5)
        for f in folds:
            self.assertGreaterEqual(f["oos_start"], f["train_effective_end"])
            self.assertLess(f["train_effective_end"], f["oos_end"])

    def test_invalid_arguments_return_no_folds(self):
        self.assertEqual(split_folds(0, 100, 50), [])
        self.assertEqual(split_folds(500, 0, 50), [])
        self.assertEqual(split_folds(500, 100, 0), [])
        self.assertEqual(split_folds(500, 100, 50, purge_bars=-1), [])

    def test_stride_controls_rolling_step(self):
        a = split_folds(1000, 300, 100)
        b = split_folds(1000, 300, 100, step=200)
        self.assertGreater(len(a), len(b))


class TestWalkForward(unittest.TestCase):
    def setUp(self):
        self.series = {"BTC/USDT": make_bars(800, "BTC/USDT", seed=31,
                                              trend=0.0004, vol=0.007)}
        self.cfg = load_config(overrides={
            "run": {"symbols": ["BTC/USDT"], "start": None, "end": None},
            "research": {
                "walkforward": {"enabled": True, "train_bars": 200,
                                "oos_bars": 100, "purge_bars": 10,
                                "embargo_bars": 10},
                "param_grid": {"weight": [0.5, 0.9]},
                "cost_stress": {"enabled": False, "multipliers": [0.5, 1, 2, 4]},
            },
        })

    def test_folds_have_is_and_oos_metrics(self):
        wf = run_walkforward(self.cfg, self.series)
        self.assertGreater(wf["summary"]["fold_count"], 0)
        self.assertEqual(len(wf["folds"]), wf["summary"]["fold_count"])
        for f in wf["folds"]:
            self.assertIn("is_sharpe", f)
            self.assertIn("oos_metrics", f)
            self.assertIn("sharpe", f["oos_metrics"])
            self.assertIn("weight", f["selected_params"])
            self.assertGreaterEqual(f["oos_start"], f["train_end"])
            self.assertEqual(f["purge_bars"], 10)
            self.assertEqual(f["embargo_bars"], 10)
        self.assertIn("OOS", wf["summary"]["note"])

    def test_insufficient_data_reports_gracefully(self):
        cfg = load_config(overrides={
            "research": {"walkforward": {"train_bars": 5000, "oos_bars": 500}},
        })
        wf = run_walkforward(cfg, self.series)
        self.assertEqual(wf["folds"], [])
        self.assertIn("error", wf["summary"])

    def test_param_grid_cartesian_product(self):
        out = param_grid_search(self.cfg, self.series,
                                grid={"weight": [0.4, 0.6, 0.8]})
        self.assertEqual(len(out), 3)
        self.assertTrue(all(x["ok"] for x in out))
        self.assertEqual({x["params"]["weight"] for x in out}, {0.4, 0.6, 0.8})

    def test_grid_on_fixed_region_only(self):
        out = param_grid_search(self.cfg, self.series,
                                grid={"weight": [0.5]}, region=(0, 200))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["metrics"]["bars"], 200)

    def test_cost_stress_scales_fees_and_slippage(self):
        out = cost_stress(self.cfg, self.series, multipliers=[1.0, 2.0, 4.0])
        self.assertEqual(len(out), 3)
        self.assertEqual([r["fee_taker_bps"] for r in out], [10.0, 20.0, 40.0])
        self.assertEqual([r["slippage_bps"] for r in out], [5.0, 10.0, 20.0])
        for r in out:
            self.assertIn("total_return", r["metrics"])
            self.assertIn("total_fees", r["metrics"])

    def test_cost_stress_results_are_finite_and_labelled(self):
        out = cost_stress(self.cfg, self.series, multipliers=[0.5, 4.0])
        self.assertEqual([r["multiplier"] for r in out], [0.5, 4.0])
        for r in out:
            self.assertGreaterEqual(r["metrics"]["total_fees"], 0.0)
            self.assertTrue(abs(r["metrics"]["total_return"]) < 1e6)


if __name__ == "__main__":
    unittest.main()
