"""Merge a PR by SHA only after required and observed GitHub check runs succeed.

Trusted GitHub Actions code. Does not run or check out PR head content.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

REQUIRED = {"governance-tests", "jira-pr-policy"}
BLOCKING = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
MAX_ATTEMPTS = 25
SLEEP_SECONDS = 10


def github(path, token, method="GET", payload=None):
    url = "https://api.github.com" + path
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.load(response)


def validate_checks(checks):
    """Return (ready, fatal, message), strictly requiring essential checks."""
    by_name = {}
    for check in checks:
        name = check.get("name")
        if name == "ai-review-gate":
            continue  # this is the currently running gate job
        if not isinstance(name, str) or not name:
            return False, True, "unidentified check"
        by_name.setdefault(name, []).append(check)
    if not REQUIRED.issubset(by_name):
        return False, False, "required checks missing: " + ", ".join(sorted(REQUIRED - by_name.keys()))
    for name, runs in by_name.items():
        for check in runs:
            if check.get("status") != "completed":
                return False, False, name + " still running"
            conclusion = check.get("conclusion")
            if conclusion in BLOCKING or conclusion not in ("success", "skipped", "neutral"):
                return False, True, name + " has blocking outcome: " + str(conclusion)
            if name in REQUIRED and conclusion != "success":
                return False, True, "required check did not succeed: " + name
    return True, False, "required and observed checks passed"


def main():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    number = os.environ.get("PR_NUMBER", "")
    sha = os.environ.get("EVENT_HEAD_SHA", "")
    token = os.environ.get("GH_TOKEN", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("invalid repository")
    if not re.fullmatch(r"[0-9]+", number) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("invalid PR or SHA")
    if not token:
        raise ValueError("missing GitHub token")
    root = "/repos/" + repo
    for attempt in range(MAX_ATTEMPTS):
        pr = github(root + "/pulls/" + number, token)
        if (pr.get("state") != "open" or pr.get("draft") or
                pr.get("head", {}).get("sha") != sha or
                pr.get("base", {}).get("ref") != "main"):
            raise ValueError("PR not mergeable at the reviewed SHA")
        data = github(root + "/commits/" + sha + "/check-runs?per_page=100", token)
        if data.get("total_count", 101) > 100:
            raise ValueError("check list truncated")
        ready, fatal, reason = validate_checks(data.get("check_runs", []))
        print(reason, flush=True)
        if fatal:
            raise ValueError(reason)
        if ready:
            # GitHub REST enforces the exact commit SHA and any existing branch rules.
            result = github(root + "/pulls/" + number + "/merge", token,
                            method="PUT",
                            payload={"sha": sha, "merge_method": "squash"})
            if not result.get("merged"):
                raise ValueError("GitHub did not confirm merge")
            print("MERGED " + result.get("sha", ""), flush=True)
            return 0
        if attempt + 1 < MAX_ATTEMPTS:
            time.sleep(SLEEP_SECONDS)
    raise TimeoutError("CI did not complete before merge timeout")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, TimeoutError, urllib.error.URLError, KeyError) as exc:
        print("AUTOMERGE BLOCKED: " + str(exc)[:400], file=sys.stderr)
        sys.exit(1)
