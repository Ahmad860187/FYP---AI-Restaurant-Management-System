"""One Slack thread per pull request in #all-fyp-resto (docs/collaboration/WORKFLOW.md).

Runs in GitHub Actions (.github/workflows/slack.yml) and posts:
- PR ready for review -> the PR's short summary and its reviewers (starts the thread)
- a watched CI workflow failed -> reply that @mentions the PR author, with the failed jobs
- that workflow passes again -> "green again" reply
- review submitted -> approved / changes requested (mentions the author)
- PR closed -> merged or closed reply

Dependency-free. Does nothing until the SLACK_BOT_TOKEN secret and SLACK_CHANNEL_ID
variable are configured. The Slack thread id is kept in a hidden PR comment.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from scripts.pr_metadata import JIRA_KEY, SUMMARY_FIELDS, short_summary

ROOT = Path(__file__).resolve().parents[1]
USERS_FILE = ROOT / ".github" / "slack-users.json"
WATCHED_WORKFLOWS = ("Application foundation", "Governance foundation")
MARKER = re.compile(r"<!-- slack-thread (\{.*?\}) -->")
BOT_LOGIN = "github-actions[bot]"
FAILED_CONCLUSIONS = ("failure", "timed_out")


def load_users(path: Path = USERS_FILE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def escape(text: str) -> str:
    """Slack treats &, < and > as markup; user text must not create links or mentions."""
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def mention(login: str, users: dict) -> str:
    entry = users.get(login) or {}
    if entry.get("slack_id"):
        return f"<@{entry['slack_id']}>"
    return "@" + escape(entry.get("name") or login)


def link(url: str, label: str) -> str:
    return f"<{url}|{escape(label)}>"


def pr_heading(pr: dict) -> str:
    keys = JIRA_KEY.findall(pr.get("title") or "")
    title = re.sub(r"^\s*\[SCRUM-\d+\]\s*", "", pr.get("title") or "")
    parts = [f"PR #{pr['number']}"] + keys[:1] + [escape(title)]
    return " · ".join(parts)


def opened_message(pr: dict, users: dict) -> str:
    lines = [f"🟡 *{pr_heading(pr)}*  (by {mention(pr['user']['login'], users)})"]
    summary = short_summary(pr.get("body") or "")
    if summary:
        lines += [f"*{field}:* {escape(summary[field])}" for field in SUMMARY_FIELDS if field in summary]
    else:
        lines.append("_No short summary in the PR description._")
    reviewers = [mention(r["login"], users) for r in pr.get("requested_reviewers") or []]
    if reviewers:
        lines.append("Review: " + ", ".join(reviewers))
    lines.append(link(pr["html_url"], f"Open PR #{pr['number']}"))
    return "\n".join(lines)


def failed_message(pr: dict, run: dict, jobs: list[str], users: dict) -> str:
    what = ", ".join(f"`{escape(job)}`" for job in jobs) or "a check"
    return (
        f"🔴 {mention(pr['user']['login'], users)} {what} failed in "
        f"*{escape(run['name'])}* on PR #{pr['number']} → {link(run['html_url'], 'Open the log')}"
    )


def green_message(pr: dict, run: dict) -> str:
    return f"🟢 *{escape(run['name'])}* is green again on PR #{pr['number']}"


def review_message(pr: dict, review: dict, users: dict) -> str | None:
    reviewer = mention(review["user"]["login"], users)
    url = review.get("html_url") or pr["html_url"]
    state = (review.get("state") or "").lower()
    if state == "approved":
        return f"👍 Approved by {reviewer} → {link(url, 'review')}"
    if state == "changes_requested":
        gist = " ".join((review.get("body") or "").split())
        gist = (gist[:277] + "…") if len(gist) > 280 else gist
        text = f"🟠 {mention(pr['user']['login'], users)} changes requested by {reviewer}"
        if gist:
            text += ": " + escape(gist)
        return text + f" → {link(url, 'Open the review')}"
    return None


def closed_message(pr: dict, users: dict) -> str:
    if pr.get("merged"):
        keys = JIRA_KEY.findall(pr.get("title") or "")
        who = mention((pr.get("merged_by") or {}).get("login", ""), users) if pr.get("merged_by") else "someone"
        return f"✅ Merged by {who}" + (f" · {keys[0]}" if keys else "")
    return f"⚪ PR #{pr['number']} closed without merging."


def marker_comment(state: dict) -> str:
    return (
        "Slack thread for this PR: #all-fyp-resto (kept by the Slack bot).\n"
        f"<!-- slack-thread {json.dumps(state, sort_keys=True)} -->"
    )


class Notifier:
    """Decides what to post. `github` and `slack` are injected so tests run offline."""

    def __init__(self, repo: str, github, slack, users: dict):
        self.repo, self.github, self.slack, self.users = repo, github, slack, users

    def _thread(self, number: int) -> tuple[int | None, dict]:
        comments = self.github.get(f"/repos/{self.repo}/issues/{number}/comments?per_page=100")
        for comment in comments:
            m = MARKER.search(comment.get("body") or "")
            if m and (comment.get("user") or {}).get("login") == BOT_LOGIN:
                return comment["id"], json.loads(m.group(1))
        return None, {}

    def _save(self, number: int, comment_id: int | None, state: dict) -> None:
        if comment_id is None:
            self.github.post(f"/repos/{self.repo}/issues/{number}/comments", {"body": marker_comment(state)})
        else:
            self.github.patch(f"/repos/{self.repo}/issues/comments/{comment_id}", {"body": marker_comment(state)})

    def _ensure_thread(self, pr: dict) -> tuple[int | None, dict, bool]:
        comment_id, state = self._thread(pr["number"])
        if state.get("ts"):
            return comment_id, state, False
        state = {"ts": self.slack.post(opened_message(pr, self.users)), "failing": []}
        self._save(pr["number"], comment_id, state)
        comment_id, _ = self._thread(pr["number"])
        return comment_id, state, True

    def _reply(self, pr: dict, text: str) -> None:
        _, state, _ = self._ensure_thread(pr)
        self.slack.post(text, thread_ts=state["ts"])

    def pull_request(self, event: dict) -> None:
        action, pr = event.get("action"), event["pull_request"]
        if action in ("opened", "reopened", "ready_for_review") and not pr.get("draft"):
            self._ensure_thread(pr)
        elif action == "closed":
            _, state = self._thread(pr["number"])
            if state.get("ts"):
                self.slack.post(closed_message(pr, self.users), thread_ts=state["ts"])
            elif pr.get("merged"):
                # PR opened before the bot existed: one top-level line instead of a thread.
                pr_link = link(pr["html_url"], "PR #" + str(pr["number"]))
                self.slack.post(closed_message(pr, self.users) + " · " + pr_link)

    def review(self, event: dict) -> None:
        pr = event["pull_request"]
        text = review_message(pr, event["review"], self.users)
        if text and not pr.get("draft"):
            self._reply(pr, text)

    def workflow_run(self, event: dict) -> None:
        run = event["workflow_run"]
        if run.get("name") not in WATCHED_WORKFLOWS:
            return
        for ref in run.get("pull_requests") or []:
            pr = self.github.get(f"/repos/{self.repo}/pulls/{ref['number']}")
            if pr.get("draft") or pr.get("state") != "open":
                continue
            comment_id, state, _ = self._ensure_thread(pr)
            failing = set(state.get("failing", []))
            if run.get("conclusion") in FAILED_CONCLUSIONS:
                jobs = self.github.get(f"/repos/{self.repo}/actions/runs/{run['id']}/jobs?per_page=100")
                names = [j["name"] for j in jobs.get("jobs", []) if j.get("conclusion") in FAILED_CONCLUSIONS]
                self.slack.post(failed_message(pr, run, names, self.users), thread_ts=state["ts"])
                failing.add(run["name"])
            elif run.get("conclusion") == "success" and run["name"] in failing:
                self.slack.post(green_message(pr, run), thread_ts=state["ts"])
                failing.discard(run["name"])
            else:
                continue
            state["failing"] = sorted(failing)
            self._save(pr["number"], comment_id, state)

    def handle(self, event_name: str, event: dict) -> None:
        if event_name in ("pull_request", "pull_request_target"):
            self.pull_request(event)
        elif event_name == "pull_request_review":
            self.review(event)
        elif event_name == "workflow_run":
            self.workflow_run(event)


class GitHubApi:
    def __init__(self, token: str, api: str = "https://api.github.com"):
        self.token, self.api = token, api

    def _call(self, method: str, path: str, data: dict | None = None):
        request = urllib.request.Request(
            self.api + path,
            method=method,
            data=None if data is None else json.dumps(data).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            # Name the call and the permissions GitHub accepts, so a 403 explains itself in the log.
            message = error.read().decode("utf-8", "replace")[:200]
            accepted = error.headers.get("X-Accepted-GitHub-Permissions") or "not given"
            raise RuntimeError(
                f"GitHub {method} {path} returned {error.code}: {message} (accepted permissions: {accepted})"
            ) from error

    def get(self, path: str):
        return self._call("GET", path)

    def post(self, path: str, data: dict):
        return self._call("POST", path, data)

    def patch(self, path: str, data: dict):
        return self._call("PATCH", path, data)


class SlackApi:
    def __init__(self, token: str, channel: str):
        self.token, self.channel = token, channel

    def post(self, text: str, thread_ts: str | None = None) -> str:
        payload = {"channel": self.channel, "text": text, "unfurl_links": False, "unfurl_media": False}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        request = urllib.request.Request(
            "https://slack.com/api/chat.postMessage",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json; charset=utf-8"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read())
        if not body.get("ok"):
            raise RuntimeError(f"Slack refused the message: {body.get('error')}")
        return body["ts"]


def main() -> int:
    token, channel = os.environ.get("SLACK_BOT_TOKEN"), os.environ.get("SLACK_CHANNEL_ID")
    if not token or not channel:
        print("Slack is not configured (SLACK_BOT_TOKEN secret / SLACK_CHANNEL_ID variable); nothing posted.")
        return 0
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    notifier = Notifier(
        os.environ["GITHUB_REPOSITORY"],
        GitHubApi(os.environ["GITHUB_TOKEN"]),
        SlackApi(token, channel),
        load_users(),
    )
    try:
        notifier.handle(os.environ.get("GITHUB_EVENT_NAME", ""), event)
    except (urllib.error.URLError, RuntimeError) as error:
        # A missed Slack message must never block a PR; surface it as a warning instead.
        print(f"::warning::Slack notification failed: {error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
