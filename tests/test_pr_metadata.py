"""Offline tests for the minimal Jira-linked PR metadata check."""
import unittest

from scripts.pr_metadata import validate


BODY = """Jira: SCRUM-126
Jira URL: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-126

## What and why
Create a reviewed developer collaboration foundation; this only supports SCRUM-126.

## Research and decision evidence
No technical stack selected; source-derived requirements and ADR process recorded.

## How tested
Checked the governance unit tests; application stack not chosen.

## Risks and limitations
Branch rules require manual owner activation.
"""


class PullRequestMetadataTests(unittest.TestCase):
    def test_valid_foundation_pr(self):
        self.assertEqual(validate("[SCRUM-126] Prepare collaboration policy", BODY, "main"), [])

    def test_wrong_base(self):
        self.assertTrue(any("base" in e for e in validate("[SCRUM-126] Setup", BODY, "develop")))

    def test_jira_title_mismatch(self):
        self.assertTrue(any("match" in e for e in validate("[SCRUM-129] Setup", BODY, "main")))

    def test_missing_canonical_url(self):
        self.assertTrue(any("URL" in e for e in validate("[SCRUM-126] Setup", BODY.replace("Jira URL:", "Old URL:"), "main")))

    def test_missing_explanation(self):
        modified = BODY.replace("## What and why\nCreate a reviewed developer collaboration foundation; this only supports SCRUM-126.\n", "## What and why\n")
        self.assertTrue(any("Fill section" in e for e in validate("[SCRUM-126] Setup", modified, "main")))

    def test_missing_description_key(self):
        self.assertTrue(any("Jira:" in e for e in validate("[SCRUM-126] Setup", BODY.replace("Jira: SCRUM-126", "Jira: SCRUM-99 missing"), "main")))

    def test_multiple_title_keys(self):
        self.assertTrue(any("exactly one" in e for e in validate("[SCRUM-126] [SCRUM-127] Setup", BODY, "main")))

    def test_jira_url_prefix_collision(self):
        bad = BODY.replace("/browse/SCRUM-126", "/browse/SCRUM-1260")
        self.assertTrue(any("exact canonical" in e for e in validate("[SCRUM-126] Setup", bad, "main")))

    def test_duplicate_jira_url(self):
        bad = BODY.replace("## What and why", "Jira URL: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-126\\n\\n## What and why")
        self.assertTrue(any("exactly one Jira URL" in e for e in validate("[SCRUM-126] Setup", bad, "main")))

    def test_comment_only_section_is_not_valid(self):
        bad = BODY.replace("Create a reviewed developer collaboration foundation; this only supports SCRUM-126.", "<!-- Instructions: explain what changed. -->")
        self.assertTrue(any("Fill section" in e for e in validate("[SCRUM-126] Setup", bad, "main")))

    def test_unfilled_actual_pr_template_is_invalid(self):
        from pathlib import Path
        template = Path(".github/pull_request_template.md").read_text(encoding="utf-8")
        self.assertTrue(any("Fill section" in e for e in validate("[SCRUM-126] Setup", template.replace("SCRUM-<number>", "SCRUM-126"), "main")))



if __name__ == "__main__":
    unittest.main()
