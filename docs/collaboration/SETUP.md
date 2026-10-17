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

## Collaboration rules

- One writer per implementation branch; review assistants leave notes on the PR and do not push to another author's branch without agreement.
- Keep Jira as task source of truth and GitHub as code/ADR source of truth. Link ticket keys in branch names, commits and PR titles for development tracking.
- Jira's GitHub integration, if installed by an admin, should be checked with a test PR. It is **not** assumed connected by this file.
- PR and code review notifications in Slack are optional and need separate team authorization; a Slack message does not start a Claude/ChatGPT session.
- No autonomous merge, Jira Done transition, production release or procurement; a human reviews and approves.
- Re-run the onboarding check after architecture decisions or policy changes.

## Before rollout

The repo owner must review and enable suitable main-branch protections and required checks after observing them on a test PR. CODEOWNERS alone doesn't enforce them. Verify plan-specific availability on the private personal repository. Never weaken safeguards to make setup pass.

## Slack review handoffs

**After the SCRUM-135 policy PR is independently approved and merged into `main`**, use [REVIEW_HANDOFF.md](REVIEW_HANDOFF.md) for the TechScout-style handoff. This section does **not** authorize assistant Slack messages while the policy is an unmerged proposal. After activation, a human-invoked AI assistant reviews a teammate's PR, records verified findings on GitHub, then (with Slack authorization) posts one concise fix request mentioning the correct Slack user in `#all-fyp-resto`. The author fixes their own branch and requests re-review. Without Slack integration, provide a draft; never claim a message was delivered. GitHub bot notifications do not start AI reviews.
