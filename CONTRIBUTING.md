# Contributing

How the team works is explained in [docs/collaboration/WORKFLOW.md](docs/collaboration/WORKFLOW.md).
The rules every AI agent follows are in [AGENTS.md](AGENTS.md).

The short version:

1. **Claim** a ticket in Jira (`start SCRUM-N`) before writing code — one owner, one branch.
2. **Build** on `feature/SCRUM-N-short-name` (or `fix/…`, `docs/…`) from the latest `main`.
3. **Open a small PR** to `main` with the template filled in: short summary (5 lines) and
   detailed sections. The Slack bot starts the PR's thread in #all-fyp-resto.
4. **CI must be green.** If a check fails, the bot @mentions you in the thread — `fix PR #N`.
5. **A teammate reviews** (`review PR #N`); their agent merges when they ask
   (`review and merge PR #N`) and every merge rule holds. Jira moves to Done.

No secrets or real customer, employee or payment data anywhere in the repo, Jira or Slack.
Any new technology or architecture choice needs a team-approved ADR first
([decision protocol](docs/architecture/DECISION_PROTOCOL.md)).
