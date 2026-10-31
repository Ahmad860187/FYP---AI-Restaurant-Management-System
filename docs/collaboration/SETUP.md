# Setup for each teammate

Do this once on your own machine. How we work day to day is in [WORKFLOW.md](WORKFLOW.md).

## Tools

| Tool | Version | Check |
|---|---|---|
| Node.js | 24 LTS (see `frontend/.nvmrc`) | `node --version` |
| Python | 3.13 (3.11–3.14 works) | `python --version` |
| Docker Desktop | with WSL 2 on Windows | `docker info` |
| GitHub CLI | signed in as **you** | `gh auth status` |

Then follow the README: clone the repo, `docker compose up -d db`, migrate, seed, and run the
backend and frontend.

## Team accounts and access

1. **GitHub:** sign in with your own account using
   `gh auth login --hostname github.com --git-protocol https --web` and verify
   access to `Ahmad860187/FYP---AI-Restaurant-Management-System`.
2. **Jira:** sign in to the `fyp-ai-restaurant-manager` site using your own
   Atlassian account. Confirm you can view the SCRUM board and your assigned tickets.
3. **Slack:** join **FYP--Resto** and **#all-fyp-resto**. Check the workspace before
   posting if you use several Slack accounts.
4. Read [WORKFLOW.md](WORKFLOW.md), [CONTRIBUTING.md](../../CONTRIBUTING.md) and
   the relevant ADRs. Check your ticket and existing PRs before starting work.
5. Run the root governance tests and the application checks in
   [README.md](../../README.md#verify-changes). Record any local setup failures.

## Let the Slack bot mention you

Add your Slack member ID to [`.github/slack-users.json`](../../.github/slack-users.json)
(Slack → your profile → ⋮ → **Copy member ID**) in a small PR. Member IDs are not secret.

Never paste tokens, passwords, OAuth codes or callback links into a chat, a file or a commit.
