# Contributing to the FYP restaurant product

## Work tracking and ownership

Jira SCRUM is the canonical backlog: https://fyp-ai-restaurant-manager.atlassian.net. Do not duplicate tasks in GitHub Issues. Respect the existing Jira statuses: To Do, In Progress, In Review and Done.

Each task should identify one owner, acceptance criteria, prerequisites and a **different human reviewer**. If no reviewer is specified, ask the team before requesting final approval.

## Ordinary task flow

1. Read AGENTS.md, the task's Jira description, product brief and applicable ADRs.
2. Check the current repository/branch and preserve local changes. Sync main deliberately.
3. Create a dedicated branch: feature/SCRUM-129-api-contract, fix/SCRUM-123-short-name or docs/SCRUM-126-architecture.
4. For an undecided technical choice, propose an ADR and request team approval **before implementation**.
5. Implement only approved scope; add focused tests, relevant documentation and reproducible validation.
6. Open a PR to main. Include the Jira key in the PR title, a Jira: line, its actual issue URL, summary, validation evidence and limitations.
7. Obtain independent human review of the latest commit. AI review is advisory; no assistant may impersonate a human approval.
8. After review/CI and applicable branch protections, a person merges. Then a person checks the Jira acceptance criteria and moves the ticket to Done.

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

The proposed CODEOWNERS file covers currently accepted GitHub collaborators. This file **does not itself enable branch protection**. Repository owner must separately enable required independent reviews, stale-approval dismissal and appropriate checks once verified live. Confirm whether the private personal-repository plan supports desired rules; do not bypass permissions or weaken review rules to make an integration pass.

Theana's GitHub invitation is pending as of policy creation; add her to CODEOWNERS after she accepts and has write access, via a reviewed PR.

Jira/GitHub development-panel linking is a separate setup step and is not claimed operational. Until verified, include the Jira key and direct URL in each PR manually.

## Security and credentials

No credentials, real customer/employee records, supplier invoices or private interview material in public tickets or committed fixtures. Use sample datasets and .env.example with placeholders only. Any integration with payments, third-party POS or cloud services needs an explicit design and authorization review.
