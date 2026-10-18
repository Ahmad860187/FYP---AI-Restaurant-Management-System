"""Offline regression tests for the proposed fail-closed AI review gate."""
import importlib.util
import pathlib
import tempfile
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

    def test_rename_away_from_sensitive_path_is_sensitive(self):
        renamed = {"filename": "frontend/src/notes.txt", "status": "renamed",
                   "previous_filename": ".github/workflows/release.yml"}
        self.assertTrue(gate.touches_sensitive(renamed))
        self.assertFalse(gate.touches_sensitive({"filename": "frontend/src/notes.txt"}))

    def test_missing_patch_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "missing patch"):
            gate.review_payload([{"filename": "app.py"}])

    def test_truncated_patch_fails_closed(self):
        partial = {"filename": "app.py", "patch": "@@ -1 +1,2 @@\n-old\n+new",
                   "additions": 2, "deletions": 1}
        with self.assertRaisesRegex(ValueError, "incomplete patch"):
            gate.review_payload([partial])

    def test_oversized_diff_fails_closed(self):
        big = {"filename": "app.py", "patch": "+" + "A" * 25000, "additions": 1, "deletions": 0}
        with self.assertRaisesRegex(ValueError, "review budget"):
            gate.review_payload([big])

    def test_valid_diff(self):
        d = gate.review_payload([{"filename": "app.py", "patch": "@@ -1 +1 @@\n-old\n+new",
                                  "additions": 1, "deletions": 1}])
        self.assertIn("+new", d)

    def test_disabled_by_default(self):
        with patch.dict(gate.os.environ, {"AI_REVIEW_ENABLED": "false"}, clear=True):
            self.assertEqual(gate.main(), 1)

    def test_blank_model_variable_uses_default(self):
        with patch.dict(gate.os.environ, {"AI_REVIEW_MODEL": ""}, clear=True):
            self.assertEqual(gate.model_name(), gate.DEFAULT_MODEL)
        with patch.dict(gate.os.environ, {"AI_REVIEW_MODEL": "chosen-model"}, clear=True):
            self.assertEqual(gate.model_name(), "chosen-model")

    def test_sensitive_pr_always_receives_ai_review(self):
        sha = "a" * 40
        pr = {"state": "open", "draft": False, "base": {"ref": "main"},
              "head": {"sha": sha, "repo": {"full_name": "owner/repo"}},
              "mergeable": True, "changed_files": 1}
        files = [{"filename": "AGENTS.md", "patch": "+x", "additions": 1, "deletions": 0}]
        env = {"AI_REVIEW_ENABLED": "true", "GH_TOKEN": "t", "OPENAI_API_KEY": "k",
               "GITHUB_REPOSITORY": "owner/repo", "PR_NUMBER": "8", "EVENT_HEAD_SHA": sha}
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "output"
            env["GITHUB_OUTPUT"] = str(out)
            with patch.dict(gate.os.environ, env, clear=True), \
                    patch.object(gate, "github", side_effect=[pr, files]), \
                    patch.object(gate, "ask_model") as model:
                model.return_value = {"verdict": "uncertain", "findings": [{"severity": "high", "path": "AGENTS.md", "evidence": "needs context"}]}
                self.assertEqual(gate.main(), 1)
            model.assert_called_once()
            self.assertEqual(out.read_text(encoding="utf-8"), "eligible=false\n")


if __name__ == "__main__":
    unittest.main()
