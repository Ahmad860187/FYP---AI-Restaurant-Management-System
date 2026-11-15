# Team rulebook for AI agents — FYP restaurant system

Read this at the start of every session. The human version, with examples, is
[docs/collaboration/WORKFLOW.md](docs/collaboration/WORKFLOW.md).

## Where things live

- **Jira SCRUM** ([board](https://fyp-ai-restaurant-manager.atlassian.net/jira/software/projects/SCRUM/boards/1)): what to build, who owns it, acceptance criteria. The only backlog — never create GitHub Issues.
- **This repo**: code, decisions ([ADRs](docs/architecture/)), the [API contract](docs/api/README.md), process docs.
- **Slack #all-fyp-resto**: one thread per PR (posted by the Slack bot) plus team talk. Not a source of truth.
- **Product baseline**: the September 2026 Product Vision, summarised in [docs/PROJECT_BRIEF.md](docs/PROJECT_BRIEF.md).

If sources disagree: approved ADR > Jira ticket > code and docs > Product Vision. Point out the conflict; never pick silently.

## Team and default areas

| Person | GitHub | Default area |
|---|---|---|
| Ahmad | `Ahmad860187` | API contract + frontend |
| Sidra | `sidrasmadi` | Architecture + database |
| Theana | `theanamansour` | Backend |
| Sleiman | `koumaira` | Integration + testing |

Areas are defaults for planning; the Jira assignee decides who owns a ticket.

## Start of every session

1. `git fetch`, work from the latest `main`, never lose uncommitted work.
2. Read the live Jira ticket: owner, status, acceptance criteria, dependencies.
3. Check open PRs and branches for the same ticket or area. If someone else owns it or is already on it, **stop and tell your human**.
4. Say in one line: ticket, goal, plan, checks you will run.

## Commands your human may give

| Human says | Agent does |
|---|---|
| `start SCRUM-N` | Ticket must be unassigned or assigned to your human. Assign it, move to In Progress, create `feature/SCRUM-N-short-name` from `main`. |
| `open the PR` | Run the checks, write the short + detailed summary (PR template), open the PR to `main`, request a reviewer (not the author), move Jira to In Review, comment the short summary on Jira. The Slack bot starts the thread. |
| `fix PR #N` | Read the failing checks and review comments, fix on the author's branch, push, reply in the PR's Slack thread and on GitHub. |
| `review PR #N` | Read the ticket, the diff and CI. Post the review on GitHub: approve, or request changes with exact fixes. Report back in chat. |
| `review and merge PR #N` | Review as above. If everything in **Merge rules** holds: approve, merge, delete the branch, move Jira to Done, reply ✅ in the thread. Otherwise do not merge; say why. |
| `what's next?` | Pick the top unassigned ticket in the active sprint that is not blocked; assign it to your human and run `start`. |
| `status` / `detailed status` | Short / detailed summary of the sprint from Jira + GitHub (done, in review, blocked, who is on what). |
| `prepare the sprint plan` | A **PROPOSED** plan per [SPRINT_PLANNING.md](docs/collaboration/SPRINT_PLANNING.md). Change nothing in Jira until the team approves. |
| `sprint summary` | Short version for Slack, detailed version for `docs/sprints/`. |

## Rules for code work

- **Claim before you code**: only work on tickets assigned to your human. One owner and one branch per ticket. Never push to `main` or to a teammate's branch; never force-push a shared branch.
- **Small PRs**: aim for under ~400 hand-written lines (generated files excluded); split bigger work. Merge often; do not batch everything for the sprint deadline.
- **Follow approved ADRs.** A new technology or architecture choice needs a team-approved ADR first ([decision protocol](docs/architecture/DECISION_PROTOCOL.md)).
- **Every PR**: title `[SCRUM-N] …`, the `Jira:` and `Jira URL:` lines, and every template section filled in (CI checks this).
- **Before saying "done"**, run the checks and report the real results; never invent results. Say what was not run.

```text
python -m unittest discover -s tests -v          # repo root (process checks)
cd backend  && python -m ruff format --check . && python -m ruff check . && python -m pytest
cd frontend && npm run api:check && npm run format && npm run lint && npm test && npm run build
```

Backend database tests need PostgreSQL via `TEST_DATABASE_URL`; when skipped, report them as not run.

## Summaries

- **Short summary** — five lines: **What · Why · Test · Risk · Next**. The same text goes in the PR, the Jira comment and the Slack thread.
- **Detailed summary** — the other PR template sections: what changed by area, decisions, exact test results, risks, where the reviewer should look, what the author learned.

## Slack — keep #all-fyp-resto clean

- The Slack bot (`.github/workflows/slack.yml`) owns PR threads: opened (short summary + reviewer), checks failed (@author), review result, merged.
- Agents reply **only inside the PR's thread**. Top-level posts only for status or sprint summaries your human asked for, decisions, or a blocker that needs the whole team.
- @mention only the person who must act. Do not repeat what the bot already posted.
- Never say a message was sent unless you saw it posted.

## Merge rules

The author's agent never approves or merges its own PR. The reviewer's agent may merge only when its human asks and **all** of these hold:

1. All CI checks are green.
2. Approved by someone other than the author.
3. No unresolved review threads, not a draft, no conflicts with `main`.
4. The change matches the Jira ticket's acceptance criteria (or the PR says clearly which part it covers).

Then: merge with a merge commit, delete the branch, move Jira to Done, reply ✅ in the thread. If any rule fails, do not merge — reply in the thread with the reason and @mention the author. The approval comes from the reviewer's GitHub account; the reviewer is accountable and should read at least the short summary first.

## Jira

- Agents may: To Do → In Progress (`start`), → In Review (`open the PR`), → In Progress (fixing), → Done (after a merge they performed on their human's command). Add the short summary as a comment at each step.
- Only humans: change priority, scope, estimates, sprint contents, close sprints, or reassign someone else's ticket. Exception: `start` / `what's next?` may assign an unassigned ticket in the active sprint to your own human.
- Sprint planning: the agent proposes; the Product Owner decides the order; the team agrees on owners; then the agent updates Jira.

## Safety

- No secrets, tokens or real customer, employee or payment data in code, Jira, Slack, logs or test fixtures. Use synthetic data.
- No paid services, deployments, new integrations or repository-setting changes without team approval.
- Do not rewrite unrelated files or delete someone else's work. If a rule blocks you or you are unsure, stop and ask your human.

## Product rules that always apply

- Fast, one-touch kitchen workflow with clear station and allergen information.
- Guests order without installing an app or creating an account.
- Lebanon: unreliable internet (offline scope must be explicit — order capture and kitchen dispatch on staff devices run on the in-restaurant server of ADR-0003; offline printing and cash (rest of "H6b", SCRUM-112) stay deferred), USD/LBP, Arabic and English.
- Money is exact (`Decimal`) and computed on the server. Every restaurant-owned row is scoped by `restaurant_id`.
- AI features show their evidence; humans approve consequential actions; no employee ranking, unconsented guest profiles or automatic repricing.
- Keep the restaurant product's runtime AI separate from the AI assistants that help the team build it.
