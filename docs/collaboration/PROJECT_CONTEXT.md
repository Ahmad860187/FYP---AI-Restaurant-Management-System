# Project context

Shared orientation for team members. Volatile status (tickets, PRs, CI) lives in
Jira and GitHub — check them live; never copy them here.

## Canonical locations

- **Product:** AI Restaurant Management System, a four-person Final Year Project.
- **Repository:** [Ahmad860187/FYP---AI-Restaurant-Management-System](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System); PRs target `main`.
- **Backlog, owners, acceptance criteria:** [Jira SCRUM board](https://fyp-ai-restaurant-manager.atlassian.net/jira/software/projects/SCRUM/boards/1).
- **Team channel:** [FYP--Resto / #all-fyp-resto](https://fyp--resto.slack.com/archives/C0C9X7961TN) — one thread per PR, kept clean ([Slack rules](WORKFLOW.md#4-slack--one-channel-kept-clean)).
- **Rules and workflow:** [WORKFLOW.md](WORKFLOW.md) (team process), [CONTRIBUTING.md](../../CONTRIBUTING.md) (checklist), [SETUP.md](SETUP.md) (tools).
- **Product:** [working brief](../PROJECT_BRIEF.md) of the September 2026 Product Vision, [discovery process](../product/DISCOVERY_LOOP.md), [traceability notes](../TRACEABILITY.md).
- **Technical decisions:** [ADR-0001](../architecture/ADR-0001-application-stack.md) (accepted: React/TypeScript PWA, FastAPI, PostgreSQL), [API contract](../api/README.md), [schema notes](../architecture/ordering-schema.md), [decision protocol](../architecture/DECISION_PROTOCOL.md).
- **History:** [dated setup verification, 17 Oct 2026](SETUP_VERIFICATION.md) — historical evidence, not live status.
- **Staff access decision:** [ADR-0002](../architecture/ADR-0002-staff-access.md) and
  [SCRUM-48 implementation plan](../design/SCRUM-48/PLAN.md). Theana authorized implementation on the feature branch; independent team review
  remains pending. See the ADR for the guest/staff boundary and pilot limitations.

## Common pitfalls

- Check which Slack workspace and Jira site a connection actually reaches before using it:
  the FYP ones are **FYP--Resto** and **fyp-ai-restaurant-manager**.
- The full Product Vision PDF is not in the repo; ask a teammate for it when a task depends
  on its details, and never invent its contents.
- Offline order capture and kitchen dispatch on staff devices run on the in-restaurant
  server of ADR-0003 (accepted 2026-11-16). Offline printing and cash (the rest of "H6b",
  SCRUM-112) are still **deferred**.
- Private conversations are not a shared project record; anything the team needs must be written in Jira, a PR,
  an ADR or these docs.
