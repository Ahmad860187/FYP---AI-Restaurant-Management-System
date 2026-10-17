# Four-person assistant onboarding and collaboration

Start each session with [shared project context](PROJECT_CONTEXT.md). See [October 17 setup verification](SETUP_VERIFICATION.md) for dated evidence; refresh live sources before relying on it.

## Team roster (check permissions before use)

| Member | GitHub | AI coding tool | Repo access observed Oct 17, 2026 |
|---|---|---|---|
| Ahmad | Ahmad860187 | Claude/ChatGPT | Admin |
| Sidra | sidrasmadi | Claude | Write |
| Sleiman | koumaira | Claude | Write |
| Theana | theanamansour | ChatGPT | Write |

Roles/ownership must continue to follow Jira assignees, not this roster. GitHub review permissions and CODEOWNERS membership can change. Recheck live access rather than relying on historic invitation notes.

## Local GitHub setup

1. Check `gh auth status`. If the local CLI token is invalid, run `gh auth login --hostname github.com --git-protocol https --web` and complete GitHub's browser confirmation with the intended account. Plugin authentication and terminal authentication are separate.
2. For an existing **empty** project directory, run `gh repo clone Ahmad860187/FYP---AI-Restaurant-Management-System .` from that directory. If a checkout already exists, inspect it instead of cloning over it.
3. Verify `git rev-parse --show-toplevel`, `git remote -v`, `git status --short --branch` and `git log -1 --oneline`. The remote must identify the FYP repository. Preserve uncommitted work.
4. Read the common guidance and live Jira acceptance criteria before editing. Fetch origin deliberately and create a dedicated Jira-key branch from the appropriate main revision; never push directly to main.
5. For the governance foundation, run `python -m unittest discover -s tests -v` with a trusted Python interpreter. On Windows, check `py --version` if Python is not on PATH. If neither is installed, use a known available runtime or install a compatible Python before claiming local tests passed. Report the interpreter and actual result.

Keep sign-in credentials in the operating system's credential store. Never paste access tokens, device codes or OAuth callback URLs into committed documentation or fixtures.

## Connect and verify project services

- GitHub: verify the authenticated account can read this exact repository; verify write access separately through the task branch/PR when authorized.
- Jira: select `https://fyp-ai-restaurant-manager.atlassian.net`, project `SCRUM`, verify the account identity, and read the actual ticket. Connection availability does not imply permission to change task status or sprint scope.
- Slack: select the connected account for workspace **FYP--Resto** (`T0C9C58HJCF`), then verify read access to **#all-fyp-resto** (`C0C9X7961TN`). Its [channel link](https://fyp--resto.slack.com/archives/C0C9X7961TN) avoids reusable invitation links.
- Multiple Slack accounts may be connected. Choose the intended workspace from the available account metadata; do not assume the account labelled Primary belongs to FYP or hardcode a session's account-link identifier.
- To add FYP access, use the Slack plugin's **Connect another account** control and select FYP--Resto on Slack's approval screen. Preserve unrelated existing connections.
- If the desktop flow reports `OAuth state not found` after Allow, start a fresh attempt from ChatGPT web in the same account and ChatGPT workspace. Completing the web flow succeeded during the October 17 setup; this is an observed workaround, not a guaranteed fix. Close stale authorization tabs rather than replaying an old callback URL.
- After a new connection, recheck tools in the intended chat. If the chat still exposes only the old account, try a new project chat and verify again. Successful authorization alone does not prove channel access.

## Claude Code (Ahmad, Sidra, Sleiman)

- Clone the FYP repository and create an isolated branch for the assigned Jira task.
- Run Claude Code from the correct repo root; verify CLAUDE.md imports AGENTS.md and that the agent actually read the common policy.
- Ask the agent to state the current branch, Jira task, acceptance criteria, constraints, existing ADRs and approved vs undecided choices **before** editing.
- Attach or give access to the actual relevant original Product Vision report if decisions depend on detailed source sections.
- Use GitHub PR comments as the cross-agent handoff, not a teammate's private Claude memory.

## ChatGPT (Ahmad and Theana)

- Verify repository access and connect the permitted GitHub, Jira and FYP Slack accounts. Theana already had write access at the October 17 verification.
- ChatGPT ordinary web conversations may not automatically load AGENTS.md. Explicitly ask it to fetch AGENTS.md, CONTRIBUTING.md, the task and relevant ADRs from the **correct repository/branch**.
- Read PROJECT_CONTEXT.md and confirm the loaded versions before the first change and after instruction updates. Refresh the actual Jira task, current main, relevant PRs and approved ADRs in each session.
- If a tool cannot access the code, give exact relevant files/diffs and never claim automated local testing.

## Read-only onboarding prompt

Before touching anything: identify the actual repo, branch and available integrations; read AGENTS.md, docs/collaboration/PROJECT_CONTEXT.md, CONTRIBUTING.md, and the assigned Jira SCRUM task; distinguish approved decisions from unapproved proposals; name the PR target, required human approvals, available tests and unknowns. Don't edit, deploy, send messages or change Jira status.

## Jira state and sprint-planning onboarding

Once the policy PR is approved and merged, assistants invoked by the assigned human owner may make the routine **To Do → In Progress**, **In Progress → In Review** and **In Review → In Progress** Jira updates described in [AGENTS.md](../../AGENTS.md#routine-jira-status-updates-after-team-approval), if the Jira connector is writable. Verify the live issue before every update, and never move a draft PR to In Review. Ask a human for Done, scope changes or sprint commitments.

Before a future sprint, ask an agent to prepare a proposal using [SPRINT_PLANNING.md](SPRINT_PLANNING.md), then have the human Product Owner set backlog priority and the development team approve capacity and scope. Do not treat an agent's proposed sprint as an approved Jira plan.

Repository permissions verified October 17: Ahmad admin; Sidra, Sleiman and Theana write. The older roster above preserves setup history and must not be read as current access status.

## Collaboration rules

- One writer per implementation branch; review assistants leave notes on the PR and do not push to another author's branch without agreement.
- Keep Jira as task source of truth and GitHub as code/ADR source of truth. Link ticket keys in branch names, commits and PR titles for development tracking.
- Verify the Jira/GitHub association for the actual task/PR; the October 17 record includes cached evidence for SCRUM-133. Keep explicit Jira keys and URLs even when linking is available.
- Existing GitHub pulls/reviews/workflow subscriptions and Jira notifications in Slack were observed on October 17. Changes to their destinations, event filters or new assistant messages require authorization; a Slack notification does not start a Claude/ChatGPT session.
- No autonomous merge, Jira Done transition, production release or procurement; a human reviews and approves.
- Re-run the onboarding check after architecture decisions or policy changes.

## Before rollout

The owner-configured Protect main ruleset was returned by the effective branch-rules endpoint on October 17. It requires one approval, code-owner review, dismissed stale approvals, resolved review threads, and the governance-tests and jira-pr-policy checks; it blocks deletion and force pushes and has no bypass actors. See SETUP_VERIFICATION.md for details and limits. Recheck live enforcement before rollout; CODEOWNERS alone does not enforce it. Never weaken safeguards to make setup pass.

## Slack review handoffs

**After the SCRUM-135 policy PR is independently approved and merged into `main`**, use [REVIEW_HANDOFF.md](REVIEW_HANDOFF.md) for the TechScout-style handoff. This section does **not** authorize assistant Slack messages while the policy is an unmerged proposal. After activation, a human-invoked AI assistant reviews a teammate's PR, records verified findings on GitHub, then (with Slack authorization) posts one concise fix request mentioning the correct Slack user in `#all-fyp-resto`. The author fixes their own branch and requests re-review. Without Slack integration, provide a draft; never claim a message was delivered. GitHub bot notifications do not start AI reviews.
