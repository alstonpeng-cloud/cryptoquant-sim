"""CLI end-to-end tests (F-11 / AC-11 / N-01)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from quantbt.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = {"backtest", "paper", "validate", "list-strategies", "make-sample-data"}


def run_cli(*args, flags=()):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, *flags, "-m", "quantbt.cli", *map(str, args)],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        errors="replace", env=env, timeout=240,
    )


class TestParser(unittest.TestCase):
    def test_five_subcommands_registered(self):
        p = build_parser()
        actions = [a for a in p._subparsers._group_actions if hasattr(a, "choices")]
        self.assertEqual(set(actions[0].choices), COMMANDS)

    def test_each_command_parses(self):
        p = build_parser()
        for cmd in ("backtest", "paper", "validate", "list-strategies"):
            self.assertEqual(p.parse_args([cmd]).command, cmd)
        a = p.parse_args(["paper", "--replay", "--max-bars", "10"])
        self.assertTrue(a.replay)
        self.assertEqual(a.max_bars, 10)
        self.assertEqual(p.parse_args(["make-sample-data"]).bars, 5000)

    def test_help_works(self):
        r = run_cli("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage: quantbt", r.stdout)
        for cmd in COMMANDS:
            self.assertIn(cmd, r.stdout)

    def test_help_works_without_site_packages(self):
        """N-01: zero third-party runtime dependencies."""
        r = run_cli("--help", flags=("-S",))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("usage: quantbt", r.stdout)

    def test_unknown_command_fails(self):
        self.assertNotEqual(run_cli("not-a-command").returncode, 0)


class TestCliErrors(unittest.TestCase):
    def test_invalid_interval_is_reported_clearly(self):
        r = run_cli("backtest", "--interval", "2m")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ERROR", r.stderr)

    def test_invalid_params_json_is_reported(self):
        r = run_cli("backtest", "--params", "{not json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("must be valid JSON", r.stderr)

    def test_missing_config_file_is_reported(self):
        r = run_cli("backtest", "--config", "no_such_config.json")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not found", r.stderr)


class TestCliEndToEnd(unittest.TestCase):
    def test_list_strategies(self):
        r = run_cli("list-strategies")
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("ema_trend", "bb_rsi_reversion", "atr_breakout"):
            self.assertIn(name, r.stdout)

    def test_backtest_command(self):
        with tempfile.TemporaryDirectory() as td:
            r = run_cli("backtest", "--config", "config/backtest.example.json",
                        "--bars", "300", "-o", td)
            self.assertEqual(r.returncode, 0, r.stderr)
            for f in ("result.json", "report.md", "report.html",
                      "trades.csv", "signals.jsonl"):
                self.assertTrue((Path(td) / f).exists(), f)
            d = json.loads((Path(td) / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(d["summary"]["mode"], "backtest")
            self.assertTrue(d["meta"]["data_is_synthetic"])

    def test_paper_replay_command_is_signal_only(self):
        with tempfile.TemporaryDirectory() as td:
            r = run_cli("paper", "--config", "config/paper.example.json",
                        "--replay", "--bars", "200", "--max-bars", "40", "-o", td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("真实订单数: 0", r.stdout)
            self.assertTrue((Path(td) / "signals.jsonl").exists())
            self.assertTrue((Path(td) / "positions.json").exists())
            self.assertTrue((Path(td) / "audit.log").exists())

    def test_validate_command(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "v.json"
            r = run_cli("validate", "--config", "config/backtest.example.json",
                        "--bars", "400", "--truncate-at", "200", "--output", out)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            d = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(d["ok"])
            self.assertTrue(d["checks"]["truncate_replay"]["pass"])
            self.assertTrue(d["checks"]["static_safety_scan"]["pass"])

    def test_make_sample_data_marks_synthetic(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "s.csv"
            r = run_cli("make-sample-data", "--out", out, "--bars", "100")
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = out.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 201)
            self.assertIn("synthetic", lines[0])
            self.assertIn("SYNTHETIC", r.stdout)


if __name__ == "__main__":
    unittest.main()
