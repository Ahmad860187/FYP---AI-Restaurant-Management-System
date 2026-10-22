# How we work — team workflow

This is the human guide. The rules every AI agent follows are in [AGENTS.md](../../AGENTS.md);
this page explains them with examples.

**The idea in one line:** each of us works through our own AI agent; the agents coordinate
through Jira, GitHub PRs and one Slack thread per PR; people decide what to build and the
reviewer's agent merges only when its human asks.

## 1. The life of one ticket

**1 — Start.** You tell your agent `start SCRUM-36`.
The agent assigns the ticket to you, moves it to **In Progress** and creates the branch.

**2 — Open the PR.** When the work is ready you say `open the PR`.
The agent runs the checks, writes the short and detailed summary, opens the PR, picks a
reviewer and moves Jira to **In Review**. The Slack bot starts a thread in #all-fyp-resto:

```text
🟡 PR #20 · SCRUM-36 · Kitchen screen shows only my station  (by @Ahmad)
What: kitchen screen now filters orders by station
Why: SCRUM-36 — cooks see only their own items
Test: 18 tests pass · CI green
Risk: none known
Next: @Sleiman please review → Open PR #20
```

**3 — A check fails.** The bot replies in the same thread and mentions the author:

```text
🔴 @Ahmad frontend-checks failed in "Application foundation" on PR #20 → Open the log
```

You say `fix PR #20`; your agent reads the error, fixes it, pushes and replies in the thread.
When the check passes again the bot replies `🟢 Application foundation is green again`.

**4 — Review.** Sleiman tells his agent `review PR #20` (or `review and merge PR #20`).

- Problems → his agent posts the review on GitHub; the bot replies
  `🟠 @Ahmad changes requested by @Sleiman: …`. Go back to step 3.
- Good → his agent approves (`👍 approved by @Sleiman`) and, if he asked, merges.

**5 — Merged.** The bot replies `✅ Merged by @Sleiman · SCRUM-36`; Sleiman's agent moves the
ticket to **Done** and deletes the branch. One thread tells the whole story.

## 2. What to say to your agent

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

## 3. Two kinds of summary

**Short summary — 5 lines.** Same text in the PR, the Jira comment and the Slack thread.

```text
What: <what changed, one line>
Why:  <ticket + the reason>
Test: <checks run and result>
Risk: <known risks, or "none known">
Next: <who must do what>
```

**Detailed summary — the rest of the PR.** What changed by area (frontend / backend /
database / docs), decisions and why, exact test commands and results, risks and
follow-ups, where the reviewer should look first, and "what I learned" — two or three lines
so every teammate can explain the change at the defence.

The same two levels exist for the whole project: `status` vs `detailed status`, and the
sprint summary (short in Slack, detailed in `docs/sprints/sprint-N.md`).

## 4. Slack — one channel, kept clean

- **#all-fyp-resto** is the only channel. Every PR gets **one thread**; everything about that
  PR goes inside it.
- The **Slack bot** posts: PR opened (short summary + reviewer), checks failed (@author),
  checks green again, review result, merged or closed.
- **Agents** reply only inside the PR thread. Top-level messages are for people: questions,
  decisions, sprint summaries, and blockers that need the whole team.
- **Mentions** only for the person who must act.
- The old GitHub and Jira app notifications are switched off so the channel stays readable
  (see setup below).

## 5. Merge rules

The author's agent never approves or merges its own PR. The reviewer's agent merges only when
its human asks **and** all of these are true:

1. All CI checks are green (`governance-tests`, `jira-pr-policy`, `backend-checks`,
   `frontend-checks`, `compose-smoke`).
2. Approved by someone other than the author.
3. No open review threads, not a draft, no conflicts with `main`.
4. The change matches the ticket's acceptance criteria (or says clearly which part it covers).

GitHub enforces 1–3 through the "Protect main" ruleset, so nobody can push straight to `main`
or merge an unreviewed PR — not even by accident. The approval is posted from the reviewer's
account and labelled AI-assisted: the reviewer is still responsible, so read at least the
short summary before saying "merge".

## 6. Choosing what to build and who starts

**Before each sprint — one planning meeting (~30 min).**

1. Someone says `prepare the sprint plan`. The agent proposes a sprint goal, tickets from the
   Jira backlog in dependency order, suggested owners by area, and a size close to what we
   finished last sprint. Nothing changes in Jira yet.
2. The **Product Owner** (one of us; we choose who, fixed or rotating) decides the order.
3. The team agrees on owners and swaps if needed.
4. Only then the agent updates Jira: sprint goal, owners, sprint started.

**Default areas** (from Sprint 1; rotate sometimes so everyone knows the whole system):

| Person | Area |
|---|---|
| Ahmad | API contract + frontend |
| Sidra | Architecture + database |
| Theana | Backend |
| Sleiman | Integration + testing |

**During the sprint:**

- You only start tickets assigned to you — the agent checks Jira and open PRs first, so two
  people never build the same thing.
- Tickets that others are waiting on go first; the agent warns when a ticket is blocked.
- Finished early? Say `what's next?`.
- Keep PRs small and merge often; do not save everything for the last night.

**End of sprint:** `sprint summary`, a short demo where each person shows and explains what
they merged, a 5-minute retrospective (what worked, what to change), then the next planning.

## 7. One-time setup

### Ahmad (repository admin)

**A. Turn branch protection back on** — GitHub → repo **Settings → Rules → Rulesets →
New ruleset → New branch ruleset**:

- Name `Protect main`, Enforcement **Active**, Target branches → **Include default branch**.
- ✅ Restrict deletions · ✅ Block force pushes.
- ✅ Require a pull request before merging → Required approvals **1** → ✅ Dismiss stale
  approvals when new commits are pushed → ✅ Require conversation resolution before merging.
- ✅ Require status checks to pass → add `governance-tests`, `jira-pr-policy`,
  `backend-checks`, `frontend-checks`, `compose-smoke`.
- Leave the bypass list empty. Save.

**B. Create the Slack bot** (lets GitHub post the PR threads):

1. Go to <https://api.slack.com/apps> → **Create New App → From scratch** → name `FYP Bot`,
   workspace **FYP--Resto**.
2. **OAuth & Permissions → Bot Token Scopes** → add `chat:write`.
3. **Install to Workspace → Allow**, then copy the **Bot User OAuth Token** (`xoxb-…`).
   Never paste it into a chat, a file or a commit.
4. In Slack, in #all-fyp-resto: `/invite @FYP Bot`.
5. GitHub repo → **Settings → Secrets and variables → Actions**:
   - **Secrets** → New → `SLACK_BOT_TOKEN` = the token.
   - **Variables** → New → `SLACK_CHANNEL_ID` = `C0C9X7961TN`.

Until these exist the Slack workflow does nothing (it logs "Slack is not configured").

**C. Switch off the old noisy notifications** in #all-fyp-resto:

- GitHub app: `/github unsubscribe Ahmad860187/FYP---AI-Restaurant-Management-System pulls reviews comments workflows`
- Jira app: `/jira notify`, then remove (or narrow) the #all-fyp-resto subscription.

### Everyone (once)

1. Add your **Slack member ID** to [`.github/slack-users.json`](../../.github/slack-users.json)
   (Slack → your profile → ⋮ → **Copy member ID**) so the bot can @mention you. Member IDs
   are not secret. Until then the bot writes your name without a ping.
2. Tools: Node.js 24, Python 3.13, Docker Desktop (WSL 2 on Windows), GitHub CLI signed in as
   yourself. Details in [SETUP.md](SETUP.md).
3. Connect your agent to GitHub, Jira (your own Atlassian account, site
   `fyp-ai-restaurant-manager`) and Slack (workspace FYP--Resto).
4. Claude Code loads AGENTS.md automatically. Codex reads AGENTS.md. In ChatGPT on the web,
   start with: *"Read AGENTS.md and docs/collaboration/WORKFLOW.md from the main branch of
   the FYP repo and follow them."*
