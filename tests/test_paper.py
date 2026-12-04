"""Paper / signal-only engine tests (F-09 / F-10 / F-14 / AC-09 / AC-14)."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from quantbt.core.config import load_config
from quantbt.engine.backtest import BacktestEngine
from quantbt.engine.paper import PaperEngine
from quantbt.engine.safety import SafetyGuard
from quantbt.strategy import STRATEGIES
from tests.helpers import InMemoryFeed, make_bars, signal_keys


def paper_cfg(series, outdir, max_bars=0, name="ema_trend", params=None):
    return load_config(overrides={
        "run": {"mode": "paper", "symbols": list(series), "start": None, "end": None},
        "strategy": {"name": name,
                     "params": dict(params if params is not None
                                    else STRATEGIES[name].default_params)},
        "paper": {"mode": "replay", "max_bars": max_bars, "speed": 0.0,
                  "output_dir": str(outdir)},
    })


def run_paper(series, outdir, max_bars=0, verbose=False):
    cfg = paper_cfg(series, outdir, max_bars)
    feed = InMemoryFeed(series)
    guard = SafetyGuard(Path(outdir) / "audit.log", verbose=verbose)
    engine = PaperEngine(cfg, feed=feed, guard=guard)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = engine.run()
    return result, engine, cfg, buf.getvalue()


class TestPaperSafety(unittest.TestCase):
    def test_outputs_and_zero_real_orders(self):
        series = {"BTC/USDT": make_bars(120, "BTC/USDT", seed=1),
                  "ETH/USDT": make_bars(120, "ETH/USDT", seed=2)}
        with tempfile.TemporaryDirectory() as td:
            res, engine, _, out = run_paper(series, td, verbose=True)
            self.assertEqual(res.mode, "paper")
            self.assertEqual(res.meta["safety"]["real_orders"], 0)
            self.assertEqual(res.meta["safety"]["static_scan_violations"], 0)
            self.assertEqual(out.count("MODE = PAPER"), 1)
            self.assertTrue((Path(td) / "signals.jsonl").exists())
            self.assertTrue((Path(td) / "positions.json").exists())
            self.assertTrue((Path(td) / "audit.log").exists())
            lines = (Path(td) / "signals.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), len(res.signals))
            row = json.loads(lines[0])
            self.assertEqual(row["mode"], "PAPER_SIGNAL_ONLY")
            self.assertIn("ts_utc", row)
            self.assertIn("source", row)
            pos = json.loads((Path(td) / "positions.json").read_text(encoding="utf-8"))
            self.assertEqual(pos["mode"], "PAPER_SIGNAL_ONLY")
            self.assertIn("simulated positions only", pos["note"])
            audit = (Path(td) / "audit.log").read_text(encoding="utf-8")
            self.assertIn("PAPER START", audit)
            self.assertIn("real_orders=0", audit)

    def test_uses_identical_execution_handler_as_backtest(self):
        series = {"BTC/USDT": make_bars(50, "BTC/USDT", seed=1)}
        with tempfile.TemporaryDirectory() as td:
            cfg = paper_cfg(series, td)
            bt = BacktestEngine(cfg, bars_by_symbol=series)
            pp = PaperEngine(cfg, feed=InMemoryFeed(series),
                             guard=SafetyGuard(None, verbose=False))
        self.assertIs(type(bt.handler), type(pp.handler))
        self.assertEqual(bt.handler.name, pp.handler.name)
        self.assertEqual(bt.cost, pp.cost)

    def test_max_bars_limits_replay(self):
        series = {"BTC/USDT": make_bars(100, "BTC/USDT", seed=1),
                  "ETH/USDT": make_bars(100, "ETH/USDT", seed=2)}
        with tempfile.TemporaryDirectory() as td:
            res, _, _, _ = run_paper(series, td, max_bars=25)
            self.assertEqual(len(res.signals), 50)
            self.assertEqual(len(res.equity_curve), 25)


class TestBacktestPaperParity(unittest.TestCase):
    def test_signal_sequences_are_identical(self):
        series = {"BTC/USDT": make_bars(300, "BTC/USDT", seed=21,
                                        trend=0.0004, vol=0.007),
                  "ETH/USDT": make_bars(300, "ETH/USDT", seed=22,
                                        trend=0.0002, vol=0.008)}
        cfg = paper_cfg(series, "artifacts/unused")
        bt = BacktestEngine(cfg, bars_by_symbol=series).run()
        with tempfile.TemporaryDirectory() as td:
            pp, _, _, _ = run_paper(series, td)
        self.assertEqual(signal_keys(bt.signals), signal_keys(pp.signals))

    def test_fills_and_trades_are_also_identical(self):
        series = {"BTC/USDT": make_bars(300, "BTC/USDT", seed=5,
                                        trend=0.0005, vol=0.008)}
        cfg = paper_cfg(series, "artifacts/unused")
        bt = BacktestEngine(cfg, bars_by_symbol=series).run()
        with tempfile.TemporaryDirectory() as td:
            pp, _, _, _ = run_paper(series, td)
        self.assertEqual([f.to_dict() for f in bt.fills],
                         [f.to_dict() for f in pp.fills])
        self.assertEqual([t.to_dict() for t in bt.trades],
                         [t.to_dict() for t in pp.trades])
        self.assertEqual([p.to_dict() for p in bt.equity_curve],
                         [p.to_dict() for p in pp.equity_curve])

    def test_parity_holds_for_all_three_strategies(self):
        for name, cls in STRATEGIES.items():
            with self.subTest(strategy=name):
                series = {"BTC/USDT": make_bars(250, "BTC/USDT", seed=13,
                                                trend=0.0004, vol=0.007)}
                cfg = paper_cfg(series, "artifacts/unused", name=name,
                                params=dict(cls.default_params))
                bt = BacktestEngine(cfg, bars_by_symbol=series).run()
                with tempfile.TemporaryDirectory() as td:
                    cfg2 = paper_cfg(series, td, name=name,
                                     params=dict(cls.default_params))
                    guard = SafetyGuard(Path(td) / "audit.log", verbose=False)
                    with contextlib.redirect_stdout(io.StringIO()):
                        pp = PaperEngine(cfg2, feed=InMemoryFeed(series),
                                         guard=guard).run()
                self.assertEqual(signal_keys(bt.signals), signal_keys(pp.signals))


if __name__ == "__main__":
    unittest.main()
