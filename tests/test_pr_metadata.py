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


if __name__ == "__main__":
    unittest.main()
