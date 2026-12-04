"""Report / artifact tests (F-12 / AC-12 / N-02 / N-05 / N-08)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from quantbt.engine.backtest import BacktestEngine
from quantbt.report import DISCLAIMER_TEXT, write_outputs
from tests.helpers import make_bars
from tests.test_engine import make_cfg


class TestReportArtifacts(unittest.TestCase):
    def setUp(self):
        self.bars = make_bars(300, "BTC/USDT", seed=17,
                              trend=0.0004, vol=0.008, synthetic=True)
        self.series = {"BTC/USDT": self.bars}
        self.cfg = make_cfg(self.series)
        self.res = BacktestEngine(self.cfg, bars_by_symbol=self.series).run()

    def test_all_five_artifacts_written(self):
        with tempfile.TemporaryDirectory() as td:
            paths = write_outputs(self.res, td, self.cfg)
            self.assertEqual(len(paths), 5)
            for p in paths.values():
                self.assertTrue(Path(p).exists(), p)
                self.assertGreater(Path(p).stat().st_size, 0)

    def test_result_json_schema_and_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            write_outputs(self.res, td, self.cfg)
            d = json.loads((Path(td) / "result.json").read_text(encoding="utf-8"))
        for key in ("meta", "metrics", "summary", "signals", "fills", "trades",
                    "equity_curve", "unfilled_signals", "extra", "research",
                    "disclaimer"):
            self.assertIn(key, d)
        meta = d["meta"]
        self.assertTrue(meta["config_hash"])
        self.assertEqual(meta["interval"], "15m")
        self.assertEqual(meta["fidelity"], "BAR_APPROX")
        self.assertTrue(meta["data_is_synthetic"])
        self.assertIn("UTC", meta["start_utc"])
        self.assertIn("UTC+8", meta["start_beijing"])
        self.assertIn("NOT real BTC/ETH", meta["data_warning"])
        self.assertEqual(d["disclaimer"], DISCLAIMER_TEXT)

    def test_markdown_and_html_include_disclaimer_and_warning(self):
        with tempfile.TemporaryDirectory() as td:
            write_outputs(self.res, td, self.cfg)
            md = (Path(td) / "report.md").read_text(encoding="utf-8")
            htm = (Path(td) / "report.html").read_text(encoding="utf-8")
        self.assertIn("不构成投资建议", md)
        self.assertIn("合成数据", md)
        self.assertIn("BAR_APPROX", md)
        self.assertIn("不构成投资建议", htm)
        self.assertIn("数据警示", htm)
        self.assertIn("<svg", htm)
        self.assertIn("<polyline", htm)
        self.assertIn("权益曲线", htm)
        self.assertIn("回撤曲线", htm)
        self.assertNotIn("cdn.", htm)
        self.assertNotIn("http://", htm.replace("http://www.w3.org", ""))

    def test_signals_jsonl_and_trades_csv(self):
        with tempfile.TemporaryDirectory() as td:
            write_outputs(self.res, td, self.cfg)
            lines = (Path(td) / "signals.jsonl").read_text(encoding="utf-8").strip().splitlines()
            head = (Path(td) / "trades.csv").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(len(lines), len(self.res.signals))
        first = json.loads(lines[0])
        self.assertIn("ts_utc", first)
        self.assertEqual(first["ts"], self.res.signals[0].ts)
        self.assertIn("trade_id", head)
        self.assertIn("net_pnl", head)

    def test_report_is_byte_deterministic_except_generated_at(self):
        res2 = BacktestEngine(self.cfg, bars_by_symbol=self.series).run()
        with tempfile.TemporaryDirectory() as td:
            write_outputs(self.res, str(Path(td) / "a"), self.cfg)
            write_outputs(res2, str(Path(td) / "b"), self.cfg)
            a = json.loads((Path(td) / "a" / "result.json").read_text(encoding="utf-8"))
            b = json.loads((Path(td) / "b" / "result.json").read_text(encoding="utf-8"))
            a["meta"].pop("generated_at")
            b["meta"].pop("generated_at")
            self.assertEqual(json.dumps(a, sort_keys=True, ensure_ascii=False),
                             json.dumps(b, sort_keys=True, ensure_ascii=False))

    def test_skip_signals_preserves_paper_signal_log(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "signals.jsonl"
            p.write_text('{"paper": true}\n', encoding="utf-8")
            write_outputs(self.res, td, self.cfg, skip_signals=True)
            self.assertEqual(p.read_text(encoding="utf-8"), '{"paper": true}\n')

    def test_research_appendix_renders(self):
        research = {"walkforward": {"folds": [], "summary": {
            "fold_count": 0, "avg_is_sharpe": 0.0, "avg_oos_sharpe": 0.0,
            "oos_positive_folds": 0, "note": "OOS segments never participate"}}}
        with tempfile.TemporaryDirectory() as td:
            write_outputs(self.res, td, self.cfg, research=research)
            md = (Path(td) / "report.md").read_text(encoding="utf-8")
        self.assertIn("研究附录", md)


if __name__ == "__main__":
    unittest.main()
