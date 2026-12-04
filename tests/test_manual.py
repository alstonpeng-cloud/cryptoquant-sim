"""Strategy-lab operating manual: definition coverage and generated artifacts.

The lab exposes 4 strategies, 6 factors, 3 combination rules, 10 cost/sizing
coefficients and 9 run options. Every single one must carry a human-readable
definition, and the shipped manual must be in sync with those definitions.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestDefinitionCoverage(unittest.TestCase):

    def test_every_strategy_and_parameter_is_documented(self):
        from quantbt.param_docs import STRATEGY_DOCS
        from quantbt.strategy import list_strategies
        strategies = list_strategies()
        self.assertEqual(len(strategies), len(STRATEGY_DOCS))
        for s in strategies:
            with self.subTest(strategy=s["name"]):
                self.assertTrue(s.get("description"), "missing description")
                self.assertTrue(s.get("entry") and s.get("exit"), "missing entry/exit rule")
                self.assertTrue(s.get("warmup_rule"), "missing warmup rule")
                self.assertTrue(s.get("bounds"), "missing bounds")
                self.assertIn(s["name"], STRATEGY_DOCS)
                for key, meta in s["param_schema"].items():
                    self.assertTrue(meta.get("help"), f"{s['name']}.{key} has no help")
                    self.assertIn(key, STRATEGY_DOCS[s["name"]]["param_help"])
                self.assertEqual(set(s["defaults"]), set(s["param_schema"]))

    def test_every_factor_and_parameter_is_documented(self):
        from quantbt.param_docs import FACTOR_DOCS
        from quantbt.strategy import factor_catalogue
        factors = factor_catalogue()
        self.assertEqual(len(factors), len(FACTOR_DOCS))
        self.assertGreaterEqual(len(factors), 6)
        for f in factors:
            with self.subTest(factor=f["name"]):
                self.assertTrue(f.get("description"), "missing description")
                self.assertTrue(f.get("formula"), "missing formula")
                self.assertTrue(f.get("warmup"), "missing warmup")
                self.assertTrue(f.get("score_range"), "missing score range")
                for key in f["defaults"]:
                    self.assertTrue(f.get("param_docs", {}).get(key),
                                    f"{f['name']}.{key} has no definition")
                self.assertEqual(set(f["defaults"]),
                                 set(f.get("param_docs", {})))

    def test_every_cost_coefficient_is_documented(self):
        from quantbt.param_docs import COST_DOCS
        from quantbt.core.config import DEFAULT_CONFIG
        wc = load_module("wc_coverage", "scripts/web_console.py")
        self.assertEqual({c["key"] for c in wc.COST_SCHEMA}, set(COST_DOCS))
        for c in wc.COST_SCHEMA:
            with self.subTest(coefficient=c["key"]):
                for field in ("definition", "formula", "effect", "range", "cli"):
                    self.assertTrue(c.get(field), f"{c['key']} missing {field}")
                self.assertIn(c["key"], DEFAULT_CONFIG["cost"])

    def test_rules_and_run_options_are_documented(self):
        from quantbt.param_docs import RUN_DOCS, RULE_DOCS
        self.assertEqual(set(RULE_DOCS), {"weighted", "vote", "any"})
        for k, v in RULE_DOCS.items():
            self.assertTrue(v.get("formula") and v.get("meaning") and v.get("use"), k)
        self.assertGreaterEqual(len(RUN_DOCS), 9)
        for k, v in RUN_DOCS.items():
            self.assertTrue(v.get("definition") and v.get("default") and v.get("cli"), k)


class TestGeneratedManual(unittest.TestCase):

    def setUp(self):
        self.gen = load_module("lab_manual_gen", "scripts/build_lab_manual.py")
        self.md_path = ROOT / "docs" / "LAB_MANUAL.md"
        self.html_path = ROOT / "artifacts" / "lab_manual.html"

    def test_markdown_is_in_sync_with_definitions(self):
        self.assertTrue(self.md_path.exists(), "run scripts/build_lab_manual.py")
        self.assertEqual(self.md_path.read_text(encoding="utf-8"),
                         "\n".join(self.gen.md_lines()))

    def test_html_is_in_sync_with_definitions(self):
        self.assertTrue(self.html_path.exists(), "run scripts/build_lab_manual.py")
        self.assertEqual(self.html_path.read_text(encoding="utf-8"),
                         self.gen.build_html(self.gen.md_lines()))

    def test_manual_covers_every_key(self):
        from quantbt.param_docs import (COST_DOCS, FACTOR_DOCS, RECIPES,
                                        RUN_DOCS, RULE_DOCS, STRATEGY_DOCS)
        md = self.md_path.read_text(encoding="utf-8")
        for group in (STRATEGY_DOCS, FACTOR_DOCS, COST_DOCS):
            for key in group:
                self.assertIn(f"`{key}`", md, f"manual misses {key}")
        for key in RULE_DOCS:
            self.assertIn(key, md)
        for key in RUN_DOCS:
            self.assertIn(key, md)
        for r in RECIPES:
            self.assertIn(r["json"], md)
        self.assertGreaterEqual(md.count("\n## "), 10)
        self.assertGreater(len(md.encode("utf-8")), 25_000)

    def test_html_manual_is_fully_rendered(self):
        h = self.html_path.read_text(encoding="utf-8")
        self.assertGreater(h.count("<h2"), 10)
        self.assertGreater(h.count("<h3"), 20)
        self.assertGreater(h.count("<table>"), 25)
        self.assertNotIn("|---", h)
        self.assertNotIn(r"\|", h)
        self.assertIn("<nav class=\"toc\">", h)

    def test_console_embeds_manual_for_offline_use(self):
        wc = load_module("wc_manual", "scripts/web_console.py")
        b = wc.build_bootstrap()
        self.assertGreater(len(b.get("manual_html", "")), 10_000)
        self.assertIn("LAB_MANUAL.md", b["doc_contents"])
        self.assertIn("<table>", b["manual_html"])


class TestConsoleWiring(unittest.TestCase):

    def test_lab_manual_button_and_inline_definitions(self):
        html = (ROOT / "webui" / "index.html").read_text(encoding="utf-8")
        for token in ('id="labManual"', 'id="manualMask"', 'id="manualFrame"',
                      'manual_html', "openManual", "closeManual",
                      "sch.definition", "f.param_docs", "f.formula",
                      "s.description", "s.warmup_rule"):
            self.assertIn(token, html)


if __name__ == "__main__":
    unittest.main()
