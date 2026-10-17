# Shared project context

This is the entry point for human-invoked Claude and ChatGPT project sessions. It holds stable orientation and tells the assistant what to refresh. Jira, repository implementation and approved ADRs retain their authority under [AGENTS.md](../../AGENTS.md).

## Canonical locations

- Product: AI Restaurant Management System, a four-person Final Year Project.
- Repository: [Ahmad860187/FYP---AI-Restaurant-Management-System](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System); PR target: `main`.
- Requirements, assignments, acceptance criteria and statuses: [Jira SCRUM](https://fyp-ai-restaurant-manager.atlassian.net/jira/software/projects/SCRUM/boards/1).
- Team discussion and existing notifications: [FYP--Resto / #all-fyp-resto](https://fyp--resto.slack.com/archives/C0C9X7961TN). Discussion does not replace Jira requirements or an approved ADR.
- Shared agent instructions: [AGENTS.md](../../AGENTS.md), imported by [CLAUDE.md](../../CLAUDE.md).
- Contribution and setup: [CONTRIBUTING.md](../../CONTRIBUTING.md), [SETUP.md](SETUP.md), and [dated verification](SETUP_VERIFICATION.md).
- Product orientation: [working brief](../PROJECT_BRIEF.md), [discovery process](../product/DISCOVERY_LOOP.md), and [traceability discrepancies](../TRACEABILITY.md).
- Technical decisions: [decision protocol](../architecture/DECISION_PROTOCOL.md) and approved ADRs in `docs/architecture/`.

The working brief summarizes the September 2026 Product Vision and Market Analysis. Obtain the original report and stakeholder prototype when a task depends on their detailed requirements; do not invent their contents or replace them with this context file.

## Refresh at the start of work

1. Verify repository identity, branch, working tree, current main revision and available integrations. Preserve local changes; do not switch another writer's branch.
2. Read the live Jira task, acceptance criteria, assignee, dependencies and comments. Confirm which human initiated the work and identify an independent human reviewer before final approval.
3. Read relevant product sources and ADRs. Distinguish Accepted decisions from proposals in open PRs. Do not infer architecture approval from a draft implementation or passing CI.
4. Check relevant open PRs, review discussions, actual CI results, active sprints and blockers. A date-stamped setup record is not a live status dashboard.
5. Verify the intended service identity. For Slack, select FYP--Resto rather than assuming an account named Primary is correct. Read Slack discussion only as needed for the task; do not send messages without authorization.
6. State the task, proposed scope, dependencies, unresolved decisions and checks before editing. Use one dedicated Jira-key branch and a Jira-linked PR to main.

Check the live merge/approval state of [PR #4 / SCRUM-133](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/4) before relying on its routine Jira-transition or sprint-planning permissions. Use those protocols only after their required human approval and merge into main, and then follow the exact current documentation. Connecting Jira does not activate a proposed policy.

## Record a useful handoff

Record material decisions, changed interfaces, unresolved blockers, original-source links and actual validation evidence in the Jira task, PR, ADR or reviewed documentation. Include a date, branch/commit and evidence link where relevant. Refresh or supersede outdated notes through the same review process; label proposals and unknowns explicitly.

Keep volatile status in its source system. Do not copy the whole backlog or maintain a competing task tracker here. Never store access tokens, temporary login codes, invite tokens, private datasets or machine-specific account-link identifiers in shared context.

## Ahmad's Slack updates

On October 17, 2026, Ahmad explicitly requested: "did you send the update on slack? pls do that everytime". For work he initiates, this is standing authorization to send concise project updates to [FYP--Resto / #all-fyp-resto](https://fyp--resto.slack.com/archives/C0C9X7961TN) after each meaningful task or review, and when a material blocker or handoff arises. Verify the workspace/account before sending; if posting is unavailable, report that the update was not sent.

Include the outcome, relevant Jira/PR links, actual validation results, remaining blockers and next action. Identify the update as AI-assisted. Use a thread for related follow-ups when appropriate and avoid duplicate summaries or routine tool-by-tool messages. Slack supplements the evidence in Jira/GitHub; it does not replace it or imply human approval.

This records Ahmad's personal communication authorization, not permission to speak for another teammate, change notification subscriptions, approve/merge PRs, transition Jira issues or change sprint scope. It does not create a background monitor. Other teammates' assistants need their own human authorization to post updates.

## What persistence provides

When an assistant loads these files, it can recover shared context in a new session. Codex supports repository AGENTS.md guidance; Claude's entry point imports the common policy. Other chat surfaces may require explicitly requesting these files from the correct branch. Verify loading instead of assuming it.

This mechanism does not guarantee personal memory across every chat, automatically refresh remote sources, or run an assistant in the background. Refresh integrations when a human starts work. Any future scheduled monitor or notification service requires its own explicit scope and authorization.

References: [Codex project instructions](https://learn.chatgpt.com/docs/agent-configuration/agents-md), [plugin account connections](https://developers.openai.com/plugins/build/auth#support-multiple-accounts).
