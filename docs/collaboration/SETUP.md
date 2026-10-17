# Four-person assistant onboarding and collaboration

## Team roster (check permissions before use)

| Member | GitHub | AI coding tool | Repo access observed Oct 16 |
|---|---|---|---|
| Ahmad | Ahmad860187 | Claude | Admin |
| Sidra | sidrasmadi | Claude | Write |
| Sleiman | koumaira | Claude | Write |
| Theana | theanamansour | ChatGPT | Pending invitation / no write access |

Roles/ownership must continue to follow Jira assignees, not this roster. GitHub review permissions and CODEOWNERS membership can change. Theana must accept her GitHub invitation before she can review or push.

## Claude Code (Ahmad, Sidra, Sleiman)

- Clone the FYP repository and create an isolated branch for the assigned Jira task.
- Run Claude Code from the correct repo root; verify CLAUDE.md imports AGENTS.md and that the agent actually read the common policy.
- Ask the agent to state the current branch, Jira task, acceptance criteria, constraints, existing ADRs and approved vs undecided choices **before** editing.
- Attach or give access to the actual relevant original Product Vision report if decisions depend on detailed source sections.
- Use GitHub PR comments as the cross-agent handoff, not a teammate's private Claude memory.

## ChatGPT (Theana)

- Accept repository invitation and connect permitted GitHub/Jira sources.
- ChatGPT ordinary web conversations may not automatically load AGENTS.md. Explicitly ask it to fetch AGENTS.md, CONTRIBUTING.md, the task and relevant ADRs from the **correct repository/branch**.
- Confirm the loaded versions before the first change and after instruction updates.
- If a tool cannot access the code, give exact relevant files/diffs and never claim automated local testing.

## Read-only onboarding prompt

Before touching anything: identify the actual repo, branch and available integrations; read AGENTS.md, CONTRIBUTING.md, and the assigned Jira SCRUM task; distinguish approved decisions from unapproved proposals; name the PR target, required human approvals, available tests and unknowns. Don't edit, deploy, send messages or change Jira status.

## Jira state and sprint-planning onboarding

Once the policy PR is approved and merged, assistants invoked by the assigned human owner may make the routine **To Do → In Progress**, **In Progress → In Review** and **In Review → In Progress** Jira updates described in [AGENTS.md](../../AGENTS.md#routine-jira-status-updates-after-team-approval), if the Jira connector is writable. Verify the live issue before every update, and never move a draft PR to In Review. Ask a human for Done, scope changes or sprint commitments.

Before a future sprint, ask an agent to prepare a proposal using [SPRINT_PLANNING.md](SPRINT_PLANNING.md), then have the human Product Owner set backlog priority and the development team approve capacity and scope. Do not treat an agent's proposed sprint as an approved Jira plan.

Repository permissions verified October 17: Ahmad admin; Sidra, Sleiman and Theana write. The older roster above preserves setup history and must not be read as current access status.

## Collaboration rules

- One writer per implementation branch; review assistants leave notes on the PR and do not push to another author's branch without agreement.
- Keep Jira as task source of truth and GitHub as code/ADR source of truth. Link ticket keys in branch names, commits and PR titles for development tracking.
- Jira's GitHub integration, if installed by an admin, should be checked with a test PR. It is **not** assumed connected by this file.
- PR and code review notifications in Slack are optional and need separate team authorization; a Slack message does not start a Claude/ChatGPT session.
- No autonomous merge, Jira Done transition, production release or procurement; a human reviews and approves.
- Re-run the onboarding check after architecture decisions or policy changes.

## Before rollout

The repo owner must review and enable suitable main-branch protections and required checks after observing them on a test PR. CODEOWNERS alone doesn't enforce them. Verify plan-specific availability on the private personal repository. Never weaken safeguards to make setup pass.
