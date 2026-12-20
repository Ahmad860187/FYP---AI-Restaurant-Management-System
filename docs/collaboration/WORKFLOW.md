# How we work — team workflow

Each developer owns a Jira ticket, builds on a focused branch and submits a pull
request for an independent teammate to review. CI checks and the Slack bot support
the process; team members make implementation, review and merge decisions.

## 1. The life of one ticket

1. **Start.** Read the Jira ticket, acceptance criteria and dependencies. Check open
   PRs and branches for overlapping work. Start only a ticket assigned to you, or
   claim an unassigned ticket agreed for the sprint. Do not reassign a teammate's
   work without agreement. Move the ticket to **In Progress**.
2. **Build.** Fetch the latest `main`, preserve any local work and create
   `feature/SCRUM-N-short-name` (or `fix/…`, `docs/…`). Keep one owner and one branch
   per ticket. Follow approved ADRs and the API contract. Do not push directly to
   `main`, push to a teammate's branch or force-push a shared branch.
3. **Open the PR.** Run the checks in [README.md](../../README.md#verify-changes),
   fill in the PR template, target `main` and request an independent reviewer.
   Use title `[SCRUM-N] …` and include the `Jira:` and `Jira URL:` lines. Move the
   ticket to **In Review** and add the short summary to Jira. The Slack bot opens
   the PR thread in #all-fyp-resto.
4. **Address feedback.** Read failed CI logs and review comments, fix the issues,
   rerun relevant checks and push the changes. Reply to the reviewer in GitHub and
   summarize progress in the PR's Slack thread. Move Jira back to **In Progress**
   while revising, then **In Review** when ready for another review.
5. **Review.** The reviewer reads the ticket, diff, test evidence and CI results,
   checks acceptance criteria and records an approval or actionable change requests
   on GitHub. Authors cannot approve their own PRs. Passing CI does not replace review.
6. **Merge.** The reviewer merges only when all merge rules below hold. Use a merge
   commit, delete the branch and update Jira to **Done** once the ticket's acceptance
   criteria are satisfied. A PR covering only part of a ticket does not complete it.
   Record the result in Jira; the Slack bot reports the merge in the PR thread.

Aim for PRs under roughly 400 handwritten lines, excluding generated files. Split
larger changes where practical and explain why a larger PR is needed.

## 2. Ownership and sources of truth

- **Jira SCRUM:** backlog, ticket ownership, acceptance criteria, dependencies and status.
  Keep work in Jira rather than opening a parallel GitHub Issues backlog.
- **GitHub:** implementation, API contracts, ADRs, test evidence and PR reviews.
- **Slack #all-fyp-resto:** discussion and notifications; record lasting decisions in
  Jira, a PR or an ADR.
- **Product baseline:** the September 2026 Product Vision, summarized in
  [PROJECT_BRIEF.md](../PROJECT_BRIEF.md).

If sources disagree, use approved ADRs, then the Jira ticket, then code and docs,
then the Product Vision. Raise the discrepancy and record its resolution.

Default areas help with planning; the Jira assignee owns the ticket:

| Person | GitHub | Default area |
|---|---|---|
| Ahmad | `Ahmad860187` | API contract + frontend |
| Sidra | `sidrasmadi` | Architecture + database |
| Theana | `theanamansour` | Backend |
| Sleiman | `koumaira` | Integration + testing |

## 3. Two kinds of summary

**Short summary — five lines.** Use the same summary in the PR and Jira comment.
The Slack bot uses the PR summary for its notification.

```text
What: <what changed, one line>
Why:  <ticket + the reason>
Test: <checks run and result>
Risk: <known risks, or "none known">
Next: <who must do what>
```

**Detailed summary — the rest of the PR.** Explain changes by area, decisions and
evidence, exact test commands and results, risks, follow-up work and reviewer focus.
Include two or three lines about what you learned so teammates can explain the
change at the defence. Report skipped or unrun checks explicitly.

## 4. Slack — one channel, kept clean

- Use **#all-fyp-resto**, with one thread per PR for its discussion and progress.
- The Slack bot posts PR opening, failed/recovered checks, review results and
  merge/closure notifications. It does not review code or approve changes.
- Reply inside the PR thread. Use top-level messages for team questions, decisions,
  sprint summaries and blockers that need everyone's attention.
- Mention only the person who needs to act. Avoid duplicating bot notifications.
- Keep secrets, tokens and real customer, employee or payment data out of messages,
  source files, logs and test fixtures. Use synthetic data for development.

## 5. Merge rules

The reviewer checks all of the following before merging:

1. All applicable CI checks pass, including `governance-tests`, `jira-pr-policy`,
   `backend-checks`, `frontend-checks`, `compose-smoke`, `restaurant-offline` and
   `browser-e2e`.
2. A teammate other than the author has reviewed and approved the current changes.
3. Review conversations are resolved, the PR is not a draft and it has no conflicts
   with `main`.
4. The implementation matches the ticket's acceptance criteria, or the PR clearly
   identifies the portion it covers and the remaining work.

Check the live GitHub ruleset when verifying enforcement. Required checks and
repository settings do not replace the reviewer's responsibility to inspect the
change. Do not bypass the review process.

## 6. Sprint planning and Jira updates

Before each sprint, the team reviews completed work, capacity, dependencies and
feedback using [SPRINT_PLANNING.md](SPRINT_PLANNING.md). The Product Owner orders
the backlog; the team agrees on scope, owners and reviewers before recording the
plan in Jira. Designate a Product Owner if the role has not been assigned.

During the sprint, ticket owners keep status and blockers current. Discuss changes
to priority, scope, estimates, sprint contents or another person's assignment with
the team before updating Jira. If you finish early, agree on the next unassigned,
unblocked task. Prioritize work that unblocks teammates.

End the sprint with a demo, acceptance review and short retrospective. Publish a
short Slack summary and a detailed record in `docs/sprints/sprint-N.md`.

## 7. Setup and repository administration

Each teammate follows [SETUP.md](SETUP.md), signs in using their own accounts and
adds their Slack member ID to [slack-users.json](../../.github/slack-users.json).

The repository administrator maintains the `Protect main` ruleset: block branch
deletion and force pushes, require a PR and at least one independent approval,
dismiss stale approvals, require resolved conversations and require the agreed CI
checks. Keep the bypass list empty. Check current configuration before making changes.

For PR notifications, the administrator configures the FYP Bot with `chat:write`,
invites it to #all-fyp-resto and sets the GitHub Actions secret `SLACK_BOT_TOKEN`
and variable `SLACK_CHANNEL_ID` (`C0C9X7961TN`). Never commit the bot token. Without
configuration the Slack workflow logs that Slack is not configured. Review existing
GitHub/Jira channel subscriptions to avoid duplicate notifications.

New technologies or architecture changes require a team-approved ADR under the
[decision protocol](../architecture/DECISION_PROTOCOL.md). Obtain team approval
before paid services, deployments, new integrations or repository-setting changes.
Preserve teammates' work and discuss ownership conflicts before proceeding.

## 8. Product constraints

- Keep the kitchen workflow fast, with one-touch actions and clear station/allergen information.
- Guests order without installing an app or creating an account.
- Support USD/LBP and Arabic/English; state offline limits explicitly. Full offline
  kitchen dispatch (H6b) remains deferred until its own approved ADR.
- Compute money exactly on the server using `Decimal`. Scope restaurant-owned rows
  by `restaurant_id`.
- Product AI features must show evidence and require human approval for consequential
  actions. Do not add employee ranking, unconsented guest profiles or automatic repricing.

## Agent-assisted work

This document is the rulebook for any assistant a teammate uses; point it here at the start of a session. Connection steps are in [SETUP.md](SETUP.md).

The author's agent never approves or merges its own PR. The reviewer's agent may merge only when its human asks and every merge rule above holds. Only humans change priority, scope, estimates, sprint contents or another person's assignment. An agent may move a ticket to In Progress (`start`), to In Review (`open the PR`), back to In Progress while fixing, and to Done after a merge it made on its human's command, adding the short summary as a Jira comment each time. Sprint plans stay proposed until the team approves them.

### What to say to your agent

| You say | What happens |
|---|---|
| `start SCRUM-N` | Assign to you, In Progress, new branch |
| `open the PR` | Checks, summaries, PR, reviewer, Jira In Review, Slack thread |
| `fix PR #N` | Fix failing checks or review comments, push, reply in the thread |
| `review PR #N` | Review on GitHub and tell you the result |
| `review and merge PR #N` | Review; if every merge rule holds: approve, merge, Jira Done, ✅ |
| `what's next?` | Takes the top unassigned, unblocked ticket of the sprint for you |
| `status` / `detailed status` | Where the sprint stands: done, in review, blocked, who is on what |
| `prepare the sprint plan` | A PROPOSED plan for the planning meeting (changes nothing) |
| `sprint summary` | End-of-sprint report: short for Slack, detailed for the repo |
