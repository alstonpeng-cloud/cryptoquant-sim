"""Regression tests for defects found while tuning the system (D-08..D-13)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from quantbt.core.config import load_config
from quantbt.engine import BacktestEngine
from quantbt.engine.walkforward import param_grid_search
from quantbt.strategy import STRATEGIES
from tests.helpers import make_bars

ROOT = Path(__file__).resolve().parents[1]
EMA = dict(STRATEGIES["ema_trend"].default_params)
SYMS = ["BTC/USDT", "ETH/USDT"]


def two_symbol_series(n=700):
    # Same seed => synchronised signals on both symbols. That is exactly the
    # case where per-symbol sizing tries to buy 0.95 x equity TWICE at the same
    # timestamp and the second order is rejected for insufficient cash.
    return {s: make_bars(n, s, seed=33, trend=0.0003, vol=0.006) for s in SYMS}


def engine(series, **cost):
    overrides = {"run": {"symbols": list(series)},
                 "strategy": {"name": "ema_trend", "params": dict(EMA)}}
    if cost:
        overrides["cost"] = cost
    return BacktestEngine(load_config(overrides=overrides),
                          bars_by_symbol=series).run()


class TestMultiSymbolSizing(unittest.TestCase):

    def test_equal_weight_removes_cash_rejections(self):
        series = two_symbol_series()
        good = engine(series)
        legacy = engine(series, position_sizing="per_symbol")
        n_good = len(good.extra["rejected_orders"])
        n_legacy = len(legacy.extra["rejected_orders"])
        self.assertEqual(n_good, 0)
        self.assertGreater(n_legacy, 0)
        self.assertTrue(all("insufficient cash" in x["reason"]
                            for x in legacy.extra["rejected_orders"]))

    def test_single_symbol_unaffected_by_sizing_mode(self):
        series = {"BTC/USDT": make_bars(700, "BTC/USDT", seed=33)}
        a = engine(series)
        b = engine(series, position_sizing="per_symbol")
        self.assertEqual(len(a.fills), len(b.fills))
        self.assertAlmostEqual(a.metrics["total_return"], b.metrics["total_return"])

    def test_rebalance_threshold_controls_churn(self):
        series = {"BTC/USDT": make_bars(700, "BTC/USDT", seed=33)}
        loose = engine(series, rebalance_threshold_bps=3000)
        tight = engine(series, rebalance_threshold_bps=0)
        self.assertLessEqual(len(loose.fills), len(tight.fills))


class TestFillTimestamp(unittest.TestCase):

    def test_next_open_stamped_at_open(self):
        bars = make_bars(400, "BTC/USDT", seed=9)
        r = engine({"BTC/USDT": bars})
        opens = {b.open_time for b in bars}
        self.assertTrue(r.fills)
        self.assertTrue(all(f.ts in opens for f in r.fills))
        self.assertEqual(r.meta["fill_model"], "bar_next_open")

    def test_close_mode_stamped_at_close(self):
        bars = make_bars(400, "BTC/USDT", seed=9)
        r = engine({"BTC/USDT": bars}, fill_price="close")
        closes = {b.close_time for b in bars}
        self.assertTrue(r.fills)
        self.assertTrue(all(f.ts in closes for f in r.fills))
        self.assertEqual(r.meta["fill_model"], "bar_next_close")


class TestEngineErgonomics(unittest.TestCase):

    def test_engine_self_builds_feed_from_config(self):
        cfg = load_config(overrides={"run": {"symbols": ["BTC/USDT"]},
                                    "data": {"source": "synthetic", "bars": 300}})
        r = BacktestEngine(cfg).run()
        self.assertEqual(len(r.bars), 300)
        self.assertTrue(r.meta["data_is_synthetic"])

    def test_grid_candidates_have_distinct_config_hashes(self):
        series = {"BTC/USDT": make_bars(400, "BTC/USDT", seed=11)}
        cfg = load_config(overrides={"run": {"symbols": ["BTC/USDT"]}})
        out = param_grid_search(cfg, series, {"fast": [8, 16]})
        self.assertEqual(len(out), 2)
        self.assertTrue(all(x["ok"] and x.get("config_hash") for x in out))
        self.assertEqual(len({x["config_hash"] for x in out}), 2)


class TestCliKnobs(unittest.TestCase):

    def test_new_cost_flags_parse(self):
        from quantbt.cli import build_parser
        args = build_parser().parse_args([
            "backtest", "--fee-bps", "12", "--slip-bps", "3",
            "--initial-cash", "50000", "--max-position-weight", "0.4",
            "--rebalance-bps", "250", "--min-notional", "20",
            "--position-sizing", "per_symbol", "--fill-price", "close",
            "--allow-short"])
        self.assertEqual(args.fee_bps, 12.0)
        self.assertEqual(args.position_sizing, "per_symbol")
        self.assertTrue(args.allow_short)

    def test_portfolio_drives_primary_backtest(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "pf"
            proc = subprocess.run(
                [sys.executable, "-m", "quantbt.cli", "backtest", "--bars", "300",
                 "--portfolio", "ema_trend,atr_breakout", "-o", str(out)],
                cwd=str(ROOT), capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            d = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(d["meta"]["strategy"]["name"], "portfolio")
            self.assertIn("portfolio", d["research"])


if __name__ == "__main__":
    unittest.main()
