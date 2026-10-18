# Contributing to the FYP restaurant product

## Work tracking and ownership

Jira SCRUM is the canonical backlog: https://fyp-ai-restaurant-manager.atlassian.net. Do not duplicate tasks in GitHub Issues. Respect the existing Jira statuses: To Do, In Progress, In Review and Done.

Each task should identify one owner, acceptance criteria and prerequisites. A separate trusted AI gate reviews each ready PR for merge; the author must not bypass that gate.

## Ordinary task flow

1. Read AGENTS.md, shared project context in docs/collaboration/PROJECT_CONTEXT.md, the live task's Jira description, product brief and applicable ADRs.
2. Check the current repository/branch and preserve local changes. Sync main deliberately.
3. Create a dedicated branch: feature/SCRUM-129-api-contract, fix/SCRUM-123-short-name or docs/SCRUM-126-architecture.
4. For an undecided technical choice, propose an ADR and request team approval **before implementation**.
5. Implement only approved scope; add focused tests, relevant documentation and reproducible validation.
6. Open a PR to main. Include the Jira key in the PR title, a Jira: line, its actual issue URL, summary, validation evidence and limitations.
7. The single automated AI reviewer evaluates the latest PR head and reports findings. Blocked or uncertain reviews must be corrected and rerun; AI approval must not be represented as a human review.
8. When the AI gate and all required CI checks pass, GitHub automatically squash-merges the PR under branch protections. A person separately checks Jira acceptance criteria and moves the ticket to Done.

Suggested PR title: [SCRUM-129] Define the menu, order and kitchen API contract.
A PR can **support** a ticket without completing it. Say so explicitly in the description.

## Routine Jira state and future-sprint planning

After this policy is reviewed and merged, the assigned owner's human-invoked AI assistant may perform **To Do → In Progress**, **In Progress → In Review**, and **In Review → In Progress** only as specified in [AGENTS.md](AGENTS.md#routine-jira-status-updates-after-team-approval). Confirm the live Jira issue and evidence first; for code, a draft PR is not ready for In Review. A human still confirms acceptance and performs **Done**. Agents may not autonomously change sprint, priority, estimates, assignment or scope.

For Sprint 2 and beyond use [the AI-assisted sprint planning protocol](docs/collaboration/SPRINT_PLANNING.md): assistants analyze and propose; the human Product Owner orders the backlog, and the team approves feasible sprint scope. Record decisions in Jira before moving work into a sprint.

## Review quality

Check task fit, shared contracts, correctness and performance, privilege boundaries, privacy, test coverage, migration risks, data evidence and user impact. For changes affecting restaurant workflows, test relevant usability, outage and partial-failure cases.

For architecture PRs, challenge evaluation criteria, experiments, vendor assumptions, running costs, operational complexity and alternative designs. A famous framework is not automatically the right choice.

Never represent passing unit tests as proof of product-market fit, production readiness or security certification.

## Repository policy activation

CODEOWNERS covers collaborators whose write access was verified on October 17, 2026. This file **does not itself enable branch protection**. The previously verified `Protect main` ruleset historically required human approval. Under SCRUM-137 the intended final configuration is a required AI-review status check plus existing CI checks, resolved review threads and force-push/deletion protection, with **zero mandatory human PR approvals**. Verify the live rules before claiming activation; merging documentation alone never changes GitHub settings. See [dated verification evidence](docs/collaboration/SETUP_VERIFICATION.md); recheck effective rules before relying on them. Do not bypass permissions or weaken review rules to make an integration pass.

Theana's write access was verified on October 17, 2026, and this change includes her in CODEOWNERS. Verify permissions again when ownership changes; historic pending-invitation notes do not override live access.

Jira's Development field reported a GitHub PR association for SCRUM-133 on October 17, 2026; the field was marked stale, so it is cached evidence rather than proof that every event is current. Include the Jira key and canonical URL in every PR regardless, and verify each task's development association after opening its PR. Existing Slack notifications are documented separately in the verification record; they do not authorize task transitions.

## Security and credentials

No credentials, real customer/employee records, supplier invoices or private interview material in public tickets or committed fixtures. Use sample datasets and .env.example with placeholders only. Any integration with payments, third-party POS or cloud services needs an explicit design and authorization review.

## Slack coordination for reviews

**Only after the SCRUM-135 policy PR is reviewed, approved and merged into `main`**, follow [the review handoff protocol](docs/collaboration/REVIEW_HANDOFF.md). Until then, this proposed guidance does not authorize Slack messages from assistants. Reviews and reproducible findings live in GitHub; after activation, use Slack `#all-fyp-resto` to notify the actual owner of an actionable blocker or reviewer of a pending PR, with direct links. Assistants only send messages when invoked for the work, equipped with Slack access and authorized for that communication. The trusted AI gate and GitHub auto-merge handle routine PR review and merge after activation; required status checks and issue acceptance remain separate.
