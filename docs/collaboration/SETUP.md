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

## Connect your AI agent

1. **GitHub** — `gh auth login --hostname github.com --git-protocol https --web`, using your own account.
2. **Jira** — connect the Atlassian connector with **your own** Atlassian account and check it
   reaches the site `fyp-ai-restaurant-manager` (not a work or other site).
3. **Slack** — connect the workspace **FYP--Resto** (channel #all-fyp-resto). If several Slack
   accounts are connected, check which one is FYP--Resto.
4. **Rules loading:**
   - Claude Code: run it from the repo root; `CLAUDE.md` loads `AGENTS.md` automatically.
   - Codex: reads `AGENTS.md` automatically.
   - ChatGPT on the web: start with *"Read AGENTS.md and docs/collaboration/WORKFLOW.md from
     the main branch of the FYP repo and follow them."*
5. Ask your agent: *"What are the team rules and what is my next ticket?"* — it should answer
   from AGENTS.md and live Jira. If it cannot, the connection is not working yet.

## Let the Slack bot mention you

Add your Slack member ID to [`.github/slack-users.json`](../../.github/slack-users.json)
(Slack → your profile → ⋮ → **Copy member ID**) in a small PR. Member IDs are not secret.

Never paste tokens, passwords, OAuth codes or callback links into a chat, a file or a commit.
