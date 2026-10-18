# GitHub review → Slack handoff protocol

**Status:** Proposed under [SCRUM-135](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-135); operative only after an independent human-reviewed PR is merged to `main`.

## Purpose and channel

Replicate the team coordination pattern used in TechScout: GitHub carries precise, durable code-review findings; Slack brings the issue to the teammate's attention and coordinates the handoff.

- **Code, CI, reviews and precise fixes:** GitHub pull requests, review threads and checks.
- **Requirement and task acceptance:** Jira `SCRUM`.
- **Review requests, blockers, coordination and short follow-ups:** [#all-fyp-resto](https://fyp--resto.slack.com/archives/C0C9X7961TN) in the `FYP--Resto` Slack workspace.
- **Long-lived decisions:** Jira, a GitHub PR, or an approved ADR; Slack is not the only durable record.

The Slack GitHub app is already subscribed to the FYP repository's `pulls`, `reviews` and `workflows` events. That sends event notifications; it **does not automatically invoke Claude, ChatGPT, or a new code-review bot**. Do not announce each push twice.

## Review and fix request: concrete sequence

1. **PR opened or updated.** Author links a Jira key, includes acceptance criteria, tests and risks; assigns an independent human reviewer on GitHub. The GitHub app notifies Slack of applicable events.
2. **Review requested.** If a teammate needs to act or an approval is blocking, the human or their **explicitly invoked** assistant posts one concise message in `#all-fyp-resto`, @mentioning the **actual requested reviewer**, with the PR URL, Jira key, specific request and any deadline agreed with the team. GitHub's reviewer assignment remains authoritative.
3. **Review against the latest head.** The reviewer and optionally their own Claude/ChatGPT assistant inspect the actual diff, current Jira acceptance criteria, approved ADRs and available tests. Distinguish confirmed defects, plausible risks and nonblocking suggestions. Do not invent test results.
4. **Blocking issue found.** First add an actionable GitHub inline review comment or PR comment: affected path/line (if known), observed failure or reproduction, impact/severity and recommended acceptance condition. Then, if a real teammate action is required, post a short Slack message **mentioning the PR author**, describing the blocker and linking the **exact GitHub finding**. The message should not replace the PR comment. An AI advisory comment must not masquerade as the human's review approval or `Request changes` decision.
5. **Author fixes and checks.** The human owner delegates edits to their assistant as appropriate, updates **their own** branch, tests the fix, responds to GitHub review threads with evidence and sends a brief Slack thread reply requesting re-review. The reviewer checks the new commit and decides to approve or request changes.
6. **Merge and acceptance.** GitHub protected branch rules, required checks and independent **human** approval control merge. A human validates Jira acceptance criteria and decides when the ticket can become `Done`. Slack updates do not themselves change Jira.

### Example review request in Slack

> @teammate Please review PR #N (`SCRUM-123`): [PR link]. GitHub review is requested. CI status: [verified result or unknown]. Please post technical findings on the PR and let us know here if there is a blocker.

### Example actionable fix handoff in Slack

> @PR-author I found a **blocking** issue in PR #N (`SCRUM-123`): [specific behavior fails and why it matters]. Reproduction and suggested fix: [GitHub review-comment link]. Please update your branch, run [relevant verification], and reply here when ready for re-review.

Only use `blocking` when the evidence supports it. Never use template placeholders or invent a Slack mention, CI result, reproduction or review link in a sent message.

## Rules for AI assistants

- **Human-initiated, evidence-based:** During a review/handoff expressly initiated by the responsible human, the assistant may post this focused review request or blocker update in `#all-fyp-resto` **if** it has a configured Slack connection and the authorization for that review includes communicating the finding. Do not send surprise DMs, general announcements or repetitive status posts. Ask before sending messages outside this project channel.
- **Never invent or auto-run:** GitHub event notifications are not automated AI review. An assistant needs an actual invocation or separate expressly approved automation; no agent is assumed to monitor pushes while nobody is running it.
- **Check identities:** Verify that the @mention is the correct **Slack member**, not simply the GitHub username. The PR author is usually the fix owner; if authorship or responsibility is unclear, ask rather than blame a person.
- **One actionable alert:** Avoid repeat Slack messages for each commit or duplicated bot notifications. Thread updates under the original request when possible. Reserve channel pings for blockers, review requests and material resolution.
- **Truthful review:** Record the verified commit SHA, test evidence, known limitations and direct PR link. Phrase unverified hypotheses as investigation requests, not proven bugs.
- **Respect branches and authority:** No assistant edits a teammate's branch, approves its own or another PR as a human, merges, moves Jira to `Done`, changes sprint scope or deploys merely because a Slack message was sent.
- **Security/privacy:** No passwords, access tokens, customer records, private logs or exploit details in public Slack. Escalate security-sensitive concerns privately to the human team and record only safe details in approved systems.
- **Missing Slack access:** Claude Code and ChatGPT each require their own authorized Slack capability. If an assistant cannot post, produce a ready-to-send draft and the direct GitHub link for the human; do not claim the message was sent. Confirm delivery before telling others it happened.

## Suggested acceptance test

Use an **existing real review with documented findings**, not a fabricated defect or a new production code push:

1. Verify `#all-fyp-resto` receives GitHub PR/review/CI events as currently configured.
2. Have one human initiate a review with an authorized assistant.
3. Agent records a genuine, evidence-backed finding on GitHub when present.
4. After permission is confirmed, agent posts **one** Slack @mention with an exact GitHub finding link.
5. Author responds in thread, addresses the defect on their branch, and asks for re-review; human reviewer decides merge.

Record observed outcomes or access gaps; do not claim this pilot passed until somebody actually runs it.
