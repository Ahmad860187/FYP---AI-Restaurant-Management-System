"""Dependency-free policy check for pull request metadata (the `jira-pr-policy` CI check)."""
import json
import os
import re
import sys
from pathlib import Path

JIRA_BASE = "https://fyp-ai-restaurant-manager.atlassian.net/browse/"
JIRA_KEY = re.compile(r"\bSCRUM-[1-9][0-9]*\b")
REQUIRED_HEADINGS = ("Short summary", "What and why", "How tested", "Risks and limitations")
# The five-line short summary posted to Slack and Jira (docs/collaboration/WORKFLOW.md).
SUMMARY_FIELDS = ("What", "Why", "Test", "Risk", "Next")
SUMMARY_LINE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?(What|Why|Test|Risk|Next):(?:\*\*)?[ \t]*(.*?)[ \t]*$",
    re.M,
)


def without_comments(text: str) -> str:
    # Guidance in the PR template is HTML-commented, not evidence of completed fields.
    return re.sub(r"<!--[\s\S]*?-->", "", (text or "").replace("\r\n", "\n"))


def section(body: str, heading: str) -> str | None:
    """Text under `## heading` up to the next `##` heading, or None if the heading is missing."""
    body = without_comments(body)
    m = re.search(r"(?m)^## " + re.escape(heading) + r"\s*$", body)
    if not m:
        return None
    return re.split(r"(?m)^##\s+", body[m.end():], maxsplit=1)[0].strip()


def short_summary(body: str) -> dict[str, str]:
    """The filled-in What/Why/Test/Risk/Next lines of the Short summary section."""
    found = {}
    for field, value in SUMMARY_LINE.findall(section(body, "Short summary") or ""):
        if value and field not in found:
            found[field] = value
    return found


def validate(title: str, body: str, base: str) -> list[str]:
    errors = []
    if base != "main":
        errors.append("PR base must be main.")
    keys = set(JIRA_KEY.findall(title or ""))
    if len(keys) != 1:
        errors.append("PR title must mention exactly one Jira issue key such as SCRUM-126.")
    # GitHub's browser editor can save CRLF; validate the same lines as LF input.
    body = (body or "").replace("\r\n", "\n")
    declarations = re.findall(r"(?m)^Jira:\s*(SCRUM-[1-9][0-9]*)\s*$", body)
    if len(declarations) != 1:
        errors.append("PR description needs exactly one Jira: SCRUM-N line.")
    elif len(keys) == 1 and declarations[0] != next(iter(keys)):
        errors.append("PR title Jira key must match the declared Jira key.")
    urls = re.findall(r"(?m)^Jira URL:[ \t]*(\S+)[ \t]*$", body)
    if len(urls) != 1:
        errors.append("PR needs exactly one Jira URL: line with the canonical issue link.")
    elif len(declarations) == 1 and urls[0] != JIRA_BASE + declarations[0]:
        errors.append("PR must link the exact canonical Jira issue URL matching the Jira key.")
    for heading in REQUIRED_HEADINGS:
        content = section(body, heading)
        if content is None:
            errors.append(f"Missing required section: {heading}.")
        elif not content or content.lower() in {"tbd", "todo", "n/a", "..."}:
            errors.append(f"Fill section: {heading}.")
    if section(body, "Short summary"):
        missing = [field for field in SUMMARY_FIELDS if field not in short_summary(body)]
        if missing:
            errors.append("Short summary needs a value for: " + ", ".join(missing) + ".")
    return errors


def main() -> int:
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    if not event_path:
        print("GITHUB_EVENT_PATH not set; only run this command in a PR GitHub Actions job.")
        return 2
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    pr = event.get("pull_request")
    if not pr:
        print("No pull_request in event; metadata validation is only applicable to PRs.")
        return 2
    errors = validate(pr.get("title", ""), pr.get("body", ""), pr.get("base", {}).get("ref", ""))
    for error in errors:
        print("ERROR:", error)
    if errors:
        return 1
    print("PR metadata valid. This does not substitute for teammate review or branch protection.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
