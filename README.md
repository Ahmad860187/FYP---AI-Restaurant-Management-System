# AI Restaurant Management System — Final Year Project

A research-led final-year project exploring a cloud-based restaurant management and intelligent decision-support product, with a potential commercial continuation.

## State of implementation

The repository is in **collaboration and architecture discovery**, not application implementation. Frontend, backend, database, hosting and model vendors have **not been selected**. No functional restaurant software is claimed.

- **Product direction:** [Working project brief](docs/PROJECT_BRIEF.md), derived from the September 2026 Product Vision and Market Analysis.
- **Work tracking:** [Jira SCRUM project](https://fyp-ai-restaurant-manager.atlassian.net/jira/software/projects/SCRUM/boards/1), with existing backlog and four current workflow statuses.
- **Agent rules:** [AGENTS.md](AGENTS.md), imported by [CLAUDE.md](CLAUDE.md).
- **Human workflow:** [CONTRIBUTING.md](CONTRIBUTING.md) and [collaborator setup](docs/collaboration/SETUP.md).
- **Shared session context:** [project context and refresh checklist](docs/collaboration/PROJECT_CONTEXT.md), with [dated setup verification](docs/collaboration/SETUP_VERIFICATION.md).
- **Architecture research and decisions:** [decision protocol](docs/architecture/DECISION_PROTOCOL.md) and [ADR template](docs/architecture/ADR_TEMPLATE.md).
- **Startup discovery:** [product validation process](docs/product/DISCOVERY_LOOP.md).
- **Known identifier discrepancies:** [traceability notes](docs/TRACEABILITY.md).
- **Review notifications and teammate fix requests:** [GitHub review → Slack handoff protocol](docs/collaboration/REVIEW_HANDOFF.md).

## Sprint planning and routine Jira progress

The team's [AI-assisted sprint planning protocol](docs/collaboration/SPRINT_PLANNING.md) explains how agents prepare dependency-aware Sprint 2+ proposals while the human Product Owner and team approve priorities, capacity, and scope. The shared [agent rules](AGENTS.md#routine-jira-status-updates-after-team-approval) permit narrowly scoped owner-initiated routine Jira transitions once approved; **Done**, merges and scope changes remain human decisions.

## First working slice

The first Jira foundation tasks (SCRUM-126 to SCRUM-132) cover architecture selection and a vertical slice: menu retrieval, order creation, storage, a basic frontend and a reproducible integration demonstration. Each task retains its existing Jira assignee. A Jira item being present does not imply an approved technology or a completed implementation.


- **AI review / auto-merge candidate (disabled):** [controlled rollout and activation checklist](docs/collaboration/AI_REVIEW_ROLLOUT.md). This is not active until human-reviewed and explicitly enabled; current human branch approval remains enforced.

## Contribution

Start from a specific Jira task, follow the common agent instructions, develop on a focused branch, submit a Jira-linked PR, and obtain an independent human review. Do not merge this governance foundation until the team agrees on it.
