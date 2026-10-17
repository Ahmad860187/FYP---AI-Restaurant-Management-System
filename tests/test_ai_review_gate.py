"""Offline regression tests for the proposed fail-closed AI review gate."""
import importlib.util
import pathlib
import unittest
from unittest.mock import patch

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "ai_review_gate.py"
spec = importlib.util.spec_from_file_location("ai_review_gate", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class ReviewGateTests(unittest.TestCase):
    def test_sensitive_files_require_human_review(self):
        for name in (".github/workflows/ci.yml", "AGENTS.md", "CLAUDE.md",
                     "backend/auth/roles.py", "docs/architecture/ADR.md",
                     "database/migrations/001.py", "docs/collaboration/policy.md"):
            with self.subTest(name=name):
                self.assertTrue(gate.sensitive(name))

    def test_normal_application_file_is_eligible_for_ai_inspection(self):
        self.assertFalse(gate.sensitive("frontend/src/App.tsx"))
        self.assertFalse(gate.sensitive("backend/app/menu.py"))

    def test_missing_patch_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "missing patch"):
            gate.review_payload([{"filename": "app.py"}])

    def test_oversized_diff_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "review budget"):
            gate.review_payload([{"filename": "app.py", "patch": "A" * 25000}])

    def test_valid_diff(self):
        d = gate.review_payload([{"filename": "app.py", "patch": "@@ -1 +1 @@\n-old\n+new"}])
        self.assertIn("+new", d)

    def test_disabled_by_default(self):
        with patch.dict(gate.os.environ, {"AI_REVIEW_ENABLED": "false"}, clear=True):
            self.assertEqual(gate.main(), 1)


if __name__ == "__main__":
    unittest.main()
