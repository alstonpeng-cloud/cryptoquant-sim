"""F-18 multi-strategy portfolio tests."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from quantbt.engine.backtest import BacktestEngine
from quantbt.engine.portfolio import (
    PortfolioStrategy, default_specs, portfolio_factory, run_portfolio,
)
from quantbt.strategy.base import StrategyError
from tests.helpers import make_bars
from tests.test_engine import make_cfg
from tests.test_cli import run_cli


class TestPortfolioStrategy(unittest.TestCase):
    def test_warmup_is_max_of_components(self):
        specs = default_specs(["ema_trend", "atr_breakout"])
        p = PortfolioStrategy(specs)
        expected = max(s.warmup_bars for s in p.sub)
        self.assertEqual(p.warmup_bars, expected)
        self.assertGreater(p.warmup_bars, 0)

    def test_factory_builds_independent_instances(self):
        f = portfolio_factory(default_specs(["ema_trend", "bb_rsi_reversion"]))
        a, b = f("BTC/USDT"), f("ETH/USDT")
        self.assertIsNot(a, b)
        self.assertEqual(len(a.sub), 2)

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(StrategyError):
            PortfolioStrategy([], "mean")
        with self.assertRaises(StrategyError):
            PortfolioStrategy(default_specs(["ema_trend"]), "bogus")
        with self.assertRaises(StrategyError):
            default_specs(["not_a_strategy"])

    def test_equal_weights(self):
        specs = default_specs(["ema_trend", "atr_breakout", "bb_rsi_reversion"])
        self.assertEqual(len(specs), 3)
        self.assertAlmostEqual(sum(w for _, _, w in specs), 1.0)

    def test_portfolio_emits_signals_and_trades(self):
        series = {"BTC/USDT": make_bars(700, seed=5, trend=0.0004, vol=0.007)}
        res = BacktestEngine(make_cfg(["BTC/USDT"]), bars_by_symbol=series,
                             strategy_factory=portfolio_factory(
                                 default_specs(["ema_trend", "atr_breakout"]))).run()
        self.assertEqual(len(res.signals), 700)
        self.assertGreater(len(res.trades), 0)
        self.assertTrue(all(s.strategy == "portfolio" for s in res.signals))

    def test_vote_rule_runs(self):
        series = {"BTC/USDT": make_bars(500, seed=6, trend=0.0004, vol=0.007)}
        res = BacktestEngine(make_cfg(["BTC/USDT"]), bars_by_symbol=series,
                             strategy_factory=portfolio_factory(
                                 default_specs(["ema_trend", "atr_breakout"]), "vote")).run()
        self.assertEqual(len(res.signals), 500)

    def test_no_lookahead_in_portfolio(self):
        base = make_bars(300, seed=7, trend=0.0004, vol=0.007)
        poisoned = list(base)
        for i in range(150, len(poisoned)):
            d = poisoned[i].to_dict()
            for k in ("o", "h", "l", "c"):
                d[k] = d[k] * 1.6
            from quantbt.core.models import Bar
            poisoned[i] = Bar(**d)
        factory = portfolio_factory(default_specs(["ema_trend", "atr_breakout"]))
        c = make_cfg(["BTC/USDT"])
        a = BacktestEngine(c, bars_by_symbol={"BTC/USDT": base},
                           strategy_factory=factory).run()
        b = BacktestEngine(c, bars_by_symbol={"BTC/USDT": poisoned},
                           strategy_factory=factory).run()
        edge = base[149].emit_ts
        ka = [(s.ts, s.direction, round(s.target_weight, 8)) for s in a.signals if s.ts <= edge]
        kb = [(s.ts, s.direction, round(s.target_weight, 8)) for s in b.signals if s.ts <= edge]
        self.assertEqual(ka, kb)


class TestRunPortfolio(unittest.TestCase):
    def test_combined_metrics_and_correlation(self):
        series = {"BTC/USDT": make_bars(700, seed=8, trend=0.0004, vol=0.007)}
        out = run_portfolio(make_cfg(["BTC/USDT"]), series,
                            default_specs(["ema_trend", "atr_breakout"]))
        self.assertEqual(out["rule"], "mean")
        self.assertEqual(len(out["components"]), 2)
        self.assertIn("sharpe", out["combined_metrics"])
        self.assertIn("ema_trend|atr_breakout", out["correlation"])
        coeff = out["correlation"]["ema_trend|atr_breakout"]
        self.assertGreaterEqual(coeff, -1.0)
        self.assertLessEqual(coeff, 1.0)
        self.assertLessEqual(len(out["equity_curve_sampled"]), 701)

    def test_cli_portfolio_flag(self):
        with tempfile.TemporaryDirectory() as td:
            r = run_cli("backtest", "--config", "config/backtest.example.json",
                        "--bars", "500", "--portfolio", "ema_trend,atr_breakout",
                        "-o", td)
            self.assertEqual(r.returncode, 0, r.stderr)
            d = json.loads((Path(td) / "result.json").read_text(encoding="utf-8"))
            self.assertIn("portfolio", d["research"])
            md = (Path(td) / "report.md").read_text(encoding="utf-8")
            self.assertIn("多策略组合", md)
            self.assertIn("相关性", md)


if __name__ == "__main__":
    unittest.main()
