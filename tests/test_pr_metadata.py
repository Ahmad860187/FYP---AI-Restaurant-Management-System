"""Offline tests for the minimal Jira-linked PR metadata check."""
import unittest

from scripts.pr_metadata import short_summary, validate


BODY = """Jira: SCRUM-126
Jira URL: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-126

## Short summary
**What:** Collaboration foundation for the team
**Why:** SCRUM-126 needs a shared way of working
**Test:** governance unit tests pass
**Risk:** branch rules need manual activation
**Next:** @Sidra please review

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
    def test_browser_crlf_metadata_matches_lf_and_preserves_summary(self):
        browser_body = BODY.replace("\n", "\r\n")
        self.assertEqual(validate("[SCRUM-126] Setup", browser_body, "main"), [])
        self.assertEqual(short_summary(browser_body), short_summary(BODY))

    def test_crlf_does_not_relax_jira_or_required_summary_checks(self):
        for bad in (
            BODY.replace("/browse/SCRUM-126", "/browse/SCRUM-1260"),
            BODY.replace("**Risk:** branch rules need manual activation", "**Risk:**"),
            BODY + "\nJira URL: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-126\n",
        ):
            with self.subTest(body=bad):
                expected = validate("[SCRUM-126] Setup", bad, "main")
                self.assertTrue(expected)
                self.assertEqual(validate("[SCRUM-126] Setup", bad.replace("\n", "\r\n"), "main"), expected)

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
        bad = BODY.replace("## What and why", "Jira URL: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-126\n\n## What and why")
        self.assertTrue(any("exactly one Jira URL" in e for e in validate("[SCRUM-126] Setup", bad, "main")))

    def test_comment_only_section_is_not_valid(self):
        bad = BODY.replace("Create a reviewed developer collaboration foundation; this only supports SCRUM-126.", "<!-- Instructions: explain what changed. -->")
        self.assertTrue(any("Fill section" in e for e in validate("[SCRUM-126] Setup", bad, "main")))

    def test_short_summary_is_parsed_with_or_without_bold(self):
        plain = BODY.replace("**What:**", "What:").replace("**Next:**", "- Next:")
        for body in (BODY, plain):
            summary = short_summary(body)
            self.assertEqual(list(summary), ["What", "Why", "Test", "Risk", "Next"])
            self.assertEqual(summary["Next"], "@Sidra please review")

    def test_missing_short_summary_section(self):
        start = BODY.index("## Short summary")
        bad = BODY[:start] + BODY[BODY.index("## What and why"):]
        self.assertTrue(any("Missing required section: Short summary" in e for e in validate("[SCRUM-126] Setup", bad, "main")))

    def test_short_summary_line_without_value(self):
        bad = BODY.replace("**Risk:** branch rules need manual activation", "**Risk:**")
        errors = validate("[SCRUM-126] Setup", bad, "main")
        self.assertIn("Short summary needs a value for: Risk.", errors)

    def test_research_section_is_optional(self):
        start = BODY.index("## Research and decision evidence")
        lighter = BODY[:start] + BODY[BODY.index("## How tested"):]
        self.assertEqual(validate("[SCRUM-126] Setup", lighter, "main"), [])

    def test_unfilled_actual_pr_template_is_invalid(self):
        from pathlib import Path
        template = Path(".github/pull_request_template.md").read_text(encoding="utf-8")
        self.assertTrue(any("Fill section" in e for e in validate("[SCRUM-126] Setup", template.replace("SCRUM-<number>", "SCRUM-126"), "main")))



if __name__ == "__main__":
    unittest.main()
