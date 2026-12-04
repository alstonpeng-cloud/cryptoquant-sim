"""Console strategy-lab API: schema, command mapping, page wiring."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_console():
    spec = importlib.util.spec_from_file_location(
        "web_console_under_test", ROOT / "scripts" / "web_console.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestConsoleSchema(unittest.TestCase):

    def setUp(self):
        self.mod = load_console()

    def test_cost_schema_and_flags_are_consistent(self):
        keys = {x["key"] for x in self.mod.COST_SCHEMA}
        self.assertGreaterEqual(len(keys), 10)
        self.assertTrue(set(self.mod.COST_FLAGS) <= keys | {"allow_short"})
        self.assertIn("allow_short", keys)

    def test_overview_exposes_everything_the_form_needs(self):
        ov = self.mod.build_overview()
        self.assertIn("cost_schema", ov)
        self.assertIn("intervals", ov)
        self.assertTrue(all("param_schema" in s for s in ov["strategies"]))
        self.assertEqual(ov["safety_violations"], 0)


class TestCommandMapping(unittest.TestCase):

    def setUp(self):
        self.mod = load_console()

    def test_all_knobs_reach_the_cli(self):
        body = {
            "strategy": "factor_combo",
            "params": {"factors": ["rsi_reversion"], "weights": {"rsi_reversion": 2.0}},
            "cost": {"fee_taker_bps": 12.0, "slippage_bps": 4.0,
                     "position_sizing": "equal_weight", "allow_short": True},
            "symbols": ["BTC/USDT", "ETH/USDT"], "interval": "5m", "bars": 500,
            "data_path": "data/real/BTC_ETH_15m_2025-01.csv",
            "grid": {"weight": [0.5, 0.9]},
            "walk_forward": True, "cost_stress": True,
        }
        cmd, err = self.mod.build_backtest_command(body, "unit_probe")
        joined = " ".join(cmd)
        self.assertEqual(err, "")
        for token in ("--params", "--fee-bps 12.0", "--slip-bps 4.0",
                      "--position-sizing equal_weight", "--allow-short",
                      "--interval 5m", "--bars 500", "--data-path",
                      "--grid", "--run-grid", "--walk-forward", "--cost-stress",
                      "-o artifacts/unit_probe"):
            self.assertIn(token, joined)
        self.assertIn('"factors":["rsi_reversion"]', joined)

    def test_bad_inputs_are_rejected_before_running(self):
        cases = [
            ({"strategy": "nope"}, "unknown strategy"),
            ({"interval": "3s"}, "unsupported interval"),
            ({"params": "not-an-object"}, "params must be an object"),
            ({"cost": {"fee_taker_bps": "abc"}}, "invalid cost"),
            ({"data_path": "C:/Windows/win.ini"}, "data path"),
            ({"grid": [1, 2]}, "grid must be an object"),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                cmd, err = self.mod.build_backtest_command(body, "x")
                self.assertIn(expected, err)
                self.assertEqual(cmd, [])


class TestPageWiring(unittest.TestCase):

    def test_lab_elements_present(self):
        html = (ROOT / "webui" / "index.html").read_text(encoding="utf-8")
        for token in ('id="lab"', 'id="labStrategy"', 'id="labParams"',
                      'id="labFactors"', 'id="labCost"', 'id="labResults"',
                      'id="labGridRows"', "collectLab", "renderLabFactors",
                      "runLabOne", "renderGridResults"):
            self.assertIn(token, html)


if __name__ == "__main__":
    unittest.main()
