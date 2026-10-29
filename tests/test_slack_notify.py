"""Offline tests for the one-thread-per-PR Slack bot (no network, no tokens)."""
import email.message
import io
import os
import re
import unittest
import urllib.error
from contextlib import redirect_stdout
from unittest import mock

from scripts.slack_notify import BOT_LOGIN, GitHubApi, Notifier, escape, load_users, main, mention

REPO = "owner/repo"
USERS = {
    "Ahmad860187": {"name": "Ahmad", "slack_id": "U_AHMAD"},
    "koumaira": {"name": "Sleiman", "slack_id": ""},
}
BODY = """Jira: SCRUM-36
Jira URL: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-36

## Short summary
**What:** kitchen screen filters orders by station
**Why:** SCRUM-36 — cooks see only their own items
**Test:** 18 tests pass
**Risk:** none known
**Next:** @Sleiman please review

## What and why
Details.
"""


def make_pr(number=20, draft=False, **extra):
    pr = {
        "number": number,
        "title": "[SCRUM-36] Kitchen screen shows only my station",
        "body": BODY,
        "draft": draft,
        "state": "open",
        "html_url": f"https://github.com/{REPO}/pull/{number}",
        "user": {"login": "Ahmad860187"},
        "requested_reviewers": [{"login": "koumaira"}],
        "merged": False,
    }
    pr.update(extra)
    return pr


class FakeGitHub:
    def __init__(self, pulls=None, jobs=None):
        self.comments, self.pulls, self.jobs, self.next_id = {}, pulls or {}, jobs or {}, 1

    def get(self, path):
        if m := re.search(r"/issues/(\d+)/comments", path):
            return [dict(c) for c in self.comments.get(int(m.group(1)), [])]
        if m := re.search(r"/pulls/(\d+)$", path):
            return self.pulls[int(m.group(1))]
        if m := re.search(r"/actions/runs/(\d+)/jobs", path):
            return {"jobs": self.jobs.get(int(m.group(1)), [])}
        raise AssertionError(path)

    def post(self, path, data):
        number = int(re.search(r"/issues/(\d+)/comments", path).group(1))
        comment = {"id": self.next_id, "body": data["body"], "user": {"login": BOT_LOGIN}}
        self.next_id += 1
        self.comments.setdefault(number, []).append(comment)
        return comment

    def patch(self, path, data):
        comment_id = int(re.search(r"/comments/(\d+)$", path).group(1))
        for comments in self.comments.values():
            for comment in comments:
                if comment["id"] == comment_id:
                    comment["body"] = data["body"]
                    return comment
        raise AssertionError(path)


class FakeSlack:
    def __init__(self):
        self.messages = []

    def post(self, text, thread_ts=None):
        ts = f"100.{len(self.messages) + 1}"
        self.messages.append({"text": text, "thread_ts": thread_ts, "ts": ts})
        return ts


def run_event(pr, conclusion, run_id=7, name="Application foundation"):
    return {
        "workflow_run": {
            "id": run_id,
            "name": name,
            "conclusion": conclusion,
            "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}",
            "pull_requests": [{"number": pr["number"]}],
        }
    }


class SlackNotifyTests(unittest.TestCase):
    def setUp(self):
        self.pr = make_pr()
        self.github = FakeGitHub(pulls={20: self.pr}, jobs={7: [
            {"name": "frontend-checks", "conclusion": "failure"},
            {"name": "backend-checks", "conclusion": "success"},
        ]})
        self.slack = FakeSlack()
        self.bot = Notifier(REPO, self.github, self.slack, USERS)

    def open_pr(self):
        self.bot.handle("pull_request_target", {"action": "opened", "pull_request": self.pr})

    def test_ready_pr_starts_one_thread_with_the_short_summary(self):
        self.open_pr()
        self.bot.handle("pull_request_target", {"action": "ready_for_review", "pull_request": self.pr})

        self.assertEqual(len(self.slack.messages), 1)
        root = self.slack.messages[0]
        self.assertIsNone(root["thread_ts"])
        self.assertIn("*PR #20 · SCRUM-36 · Kitchen screen shows only my station*", root["text"])
        self.assertIn("(by <@U_AHMAD>)", root["text"])
        self.assertIn("*What:* kitchen screen filters orders by station", root["text"])
        self.assertIn("*Next:* @Sleiman please review", root["text"])
        self.assertIn("Review: @Sleiman", root["text"])
        self.assertIn('"ts": "100.1"', self.github.comments[20][0]["body"])

    def test_draft_pr_posts_nothing(self):
        self.bot.handle("pull_request_target", {"action": "opened", "pull_request": make_pr(draft=True)})
        self.assertEqual(self.slack.messages, [])

    def test_failed_check_mentions_the_author_in_the_thread_then_green_once(self):
        self.open_pr()
        self.bot.handle("workflow_run", run_event(self.pr, "failure"))
        self.bot.handle("workflow_run", run_event(self.pr, "success"))
        self.bot.handle("workflow_run", run_event(self.pr, "success"))

        failed, green = self.slack.messages[1], self.slack.messages[2]
        self.assertEqual(len(self.slack.messages), 3)
        self.assertEqual(failed["thread_ts"], "100.1")
        self.assertIn("<@U_AHMAD> `frontend-checks` failed in *Application foundation* on PR #20", failed["text"])
        self.assertNotIn("backend-checks", failed["text"])
        self.assertIn("|Open the log>", failed["text"])
        self.assertEqual(green["thread_ts"], "100.1")
        self.assertIn("green again", green["text"])

    def test_success_without_earlier_failure_posts_nothing(self):
        self.open_pr()
        self.bot.handle("workflow_run", run_event(self.pr, "success"))
        self.assertEqual(len(self.slack.messages), 1)

    def test_other_workflows_are_ignored(self):
        self.open_pr()
        self.bot.handle("workflow_run", run_event(self.pr, "failure", name="Slack PR threads"))
        self.assertEqual(len(self.slack.messages), 1)

    def test_failure_on_pr_without_thread_creates_the_thread_first(self):
        self.bot.handle("workflow_run", run_event(self.pr, "failure"))
        self.assertIsNone(self.slack.messages[0]["thread_ts"])
        self.assertEqual(self.slack.messages[1]["thread_ts"], self.slack.messages[0]["ts"])

    def test_reviews_reply_in_the_thread(self):
        self.open_pr()
        changes = {"state": "CHANGES_REQUESTED", "body": "Rename <tag> & add a test", "user": {"login": "koumaira"},
                   "html_url": "https://github.com/owner/repo/pull/20#review-1"}
        approved = dict(changes, state="APPROVED", body="")
        comment = dict(changes, state="COMMENTED")
        for review in (changes, approved, comment):
            self.bot.handle("pull_request_review", {"pull_request": self.pr, "review": review})

        self.assertEqual(len(self.slack.messages), 3)
        self.assertIn("🟠 <@U_AHMAD> changes requested by @Sleiman: Rename &lt;tag&gt; &amp; add a test",
                      self.slack.messages[1]["text"])
        self.assertTrue(self.slack.messages[2]["text"].startswith("👍 Approved by @Sleiman"))

    def test_merge_and_close_replies(self):
        self.open_pr()
        merged = make_pr(merged=True, merged_by={"login": "koumaira"})
        self.bot.handle("pull_request_target", {"action": "closed", "pull_request": merged})
        self.assertEqual(self.slack.messages[-1]["text"], "✅ Merged by @Sleiman · SCRUM-36")
        self.assertEqual(self.slack.messages[-1]["thread_ts"], "100.1")

        self.bot.handle("pull_request_target", {"action": "closed", "pull_request": make_pr()})
        self.assertEqual(self.slack.messages[-1]["text"], "⚪ PR #20 closed without merging.")

    def test_old_pr_merged_without_thread_gets_one_line(self):
        merged = make_pr(merged=True, merged_by={"login": "Ahmad860187"})
        self.bot.handle("pull_request_target", {"action": "closed", "pull_request": merged})
        self.assertEqual(len(self.slack.messages), 1)
        self.assertIn("✅ Merged by <@U_AHMAD> · SCRUM-36 · <https://github.com/owner/repo/pull/20|PR #20>",
                      self.slack.messages[0]["text"])

    def test_pr_without_short_summary_still_posts(self):
        self.pr["body"] = "Jira: SCRUM-36"
        self.open_pr()
        self.assertIn("No short summary", self.slack.messages[0]["text"])

    def test_mentions_and_escaping(self):
        self.assertEqual(mention("Ahmad860187", USERS), "<@U_AHMAD>")
        self.assertEqual(mention("koumaira", USERS), "@Sleiman")
        self.assertEqual(mention("someone-else", USERS), "@someone-else")
        self.assertEqual(escape("<!channel> & co"), "&lt;!channel&gt; &amp; co")

    def test_repository_user_map_is_valid(self):
        users = load_users()
        self.assertEqual(set(users), {"Ahmad860187", "sidrasmadi", "koumaira", "theanamansour"})
        for entry in users.values():
            self.assertTrue(entry["name"])
            self.assertTrue(entry["slack_id"] == "" or re.fullmatch(r"[UW][A-Z0-9]{6,}", entry["slack_id"]))

    def test_github_refusal_names_the_call_and_accepted_permissions(self):
        headers = email.message.Message()
        headers["X-Accepted-GitHub-Permissions"] = "issues=write; pull_requests=write"
        refused = urllib.error.HTTPError(
            "https://api.github.com/x", 403, "Forbidden", headers,
            io.BytesIO(b'{"message":"Resource not accessible by integration"}'),
        )
        with mock.patch("urllib.request.urlopen", side_effect=refused):
            with self.assertRaises(RuntimeError) as caught:
                GitHubApi("token").post(f"/repos/{REPO}/issues/20/comments", {"body": "x"})
        message = str(caught.exception)
        self.assertIn(f"POST /repos/{REPO}/issues/20/comments returned 403", message)
        self.assertIn("Resource not accessible by integration", message)
        self.assertIn("issues=write; pull_requests=write", message)

    def test_main_without_slack_configuration_is_a_no_op(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), redirect_stdout(out):
            self.assertEqual(main(), 0)
        self.assertIn("not configured", out.getvalue())


if __name__ == "__main__":
    unittest.main()
