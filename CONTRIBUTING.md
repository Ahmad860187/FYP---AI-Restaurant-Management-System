# Contributing

Follow the [team workflow](docs/collaboration/WORKFLOW.md). The short version:

1. Read the Jira ticket and check dependencies and overlapping PRs. Claim an agreed,
   unassigned ticket or work on one assigned to you; move it to **In Progress**.
2. Build on a focused `feature/SCRUM-N-short-name` (or `fix/…`, `docs/…`) branch
   from the latest `main`. Preserve teammates' work and keep PRs small.
3. Run the [verification checks](README.md#verify-changes), fill in the PR template,
   link Jira and request a teammate's review. Move Jira to **In Review**. The Slack
   bot starts the PR thread in #all-fyp-resto.
4. Address failed checks and review feedback. Report actual results and any checks
   not run. Keep discussion in the PR and its Slack thread.
5. A teammate reviews the code and acceptance criteria, then approves or requests
   changes on GitHub. Authors cannot approve their own PRs. The reviewer merges
   only after the [merge rules](docs/collaboration/WORKFLOW.md#5-merge-rules) hold.
6. Delete the merged branch and mark Jira **Done** only when the ticket's acceptance
   criteria are met. Record outstanding work when a PR covers only part of a ticket.

Keep secrets and real customer, employee or payment data out of the repo, Jira and
Slack. New technologies and architecture changes require a team-approved ADR under
the [decision protocol](docs/architecture/DECISION_PROTOCOL.md).
