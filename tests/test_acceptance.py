"""F-15 acceptance/rework mechanism tests: verify BOTH the FAIL path and PASS path."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_acceptance():
    spec = importlib.util.spec_from_file_location(
        "acceptance_under_test", ROOT / "scripts" / "run_acceptance.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestAcceptanceMechanism(unittest.TestCase):
    def _run_with(self, check_fn, check_id="F-01"):
        """Execute main() against an isolated temp workspace, capture generated files."""
        mod = load_acceptance()
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td)
            (fake / "docs").mkdir()
            (fake / "artifacts").mkdir()
            (fake / "docs" / "PRD.md").write_text(
                " ".join(f"F-{i:02d}" for i in range(1, 16)), encoding="utf-8")
            original_root, original_checks = mod.ROOT, mod.CHECKS
            mod.ROOT = fake
            mod.CHECKS = [(check_id, "注入检查项", "P0", check_fn)]
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = mod.main()
            finally:
                mod.ROOT, mod.CHECKS = original_root, original_checks

            def read(path):
                return path.read_text(encoding="utf-8") if path.exists() else ""

            return rc, {
                "rework": read(fake / "artifacts" / "rework_list.md"),
                "report": read(fake / "docs" / "ACCEPTANCE.md"),
                "history": read(fake / "artifacts" / "acceptance_history.jsonl"),
            }

    def test_fail_path_exits_nonzero_and_generates_rework_list(self):
        rc, out = self._run_with(lambda: (False, "evidence: injected P0 defect"))
        self.assertEqual(rc, 1)
        self.assertIn("F-01", out["rework"])
        self.assertIn("打回", out["rework"])
        self.assertIn("全量重跑", out["rework"])
        self.assertIn("打回返工", out["report"])
        self.assertIn("❌ FAIL", out["report"])
        history = out["history"].strip().splitlines()
        self.assertEqual(len(history), 1)
        record = json.loads(history[0])
        self.assertFalse(record["passed"])
        self.assertEqual(record["failed"], ["F-01"])

    def test_pass_path_exits_zero_and_clears_rework_list(self):
        rc, out = self._run_with(lambda: (True, "evidence: real assertion passed"))
        self.assertEqual(rc, 0)
        self.assertIn("无需返工", out["rework"])
        self.assertIn("验收通过", out["report"])

    def test_registry_covers_all_prd_items_without_skips(self):
        mod = load_acceptance()
        ids = [c[0] for c in mod.CHECKS]
        self.assertEqual(ids[:15], [f"F-{i:02d}" for i in range(1, 16)])
        self.assertEqual(len(ids), 28)
        self.assertTrue(all(callable(c[3]) for c in mod.CHECKS))
        self.assertEqual(sum(1 for c in mod.CHECKS if c[2] == "P0"), 22)
        self.assertEqual(ids[-3:], ["F-21", "F-22", "F-23"])

    def test_p1_leftovers_are_declared_not_hidden(self):
        mod = load_acceptance()
        labels = [x[2] for x in mod.P1_FEATURES]
        self.assertIn("遗留项", labels)
        self.assertIn("已实现", labels)


if __name__ == "__main__":
    unittest.main()
