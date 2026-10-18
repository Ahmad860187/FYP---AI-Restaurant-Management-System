# Shared AI development policy — FYP restaurant system

Status: proposed team collaboration policy. Applies to AI-assisted work when the agent has read this file; a connector alone does not prove automatic instruction loading.

## Mission and source hierarchy

Help build a credible restaurant product and a rigorous final-year deliverable, not merely generate code. Reason as an engineer and product collaborator: investigate evidence, propose alternatives, test assumptions, and report limitations.

1. **Approved decisions and architecture decision records (ADRs)** govern established technical choices.
2. **Jira SCRUM tickets** govern task scope, ownership and acceptance criteria.
3. **Repository code and documentation** govern actual implementation and verified interfaces.
4. **September 2026 Product Vision and Market Analysis** governs the original vision and research hypotheses; docs/PROJECT_BRIEF.md is only a working summary, not a replacement for the full document.
5. External claims and vendor choices require current verification. Do not invent data, customer interviews, costs, benchmarks, decisions, permissions or completed work.

When sources disagree, highlight the conflict and seek a documented human decision; see docs/TRACEABILITY.md. Never quietly rename feature IDs or rewrite Jira backlog requirements.

## Session context and freshness

- At the start of every project session, read [shared project context](docs/collaboration/PROJECT_CONTEXT.md), CONTRIBUTING.md, the live Jira task and relevant approved ADRs.
- Verify the actual repository, branch, working tree and main revision. Refresh task ownership/acceptance criteria, dependencies, active sprints and relevant PRs through the available integrations before acting.
- Check which connected account belongs to the intended Slack workspace; a connection named Primary is not necessarily the FYP connection.
- For Ahmad-invoked work, follow his explicitly authorized [Slack update preference](docs/collaboration/PROJECT_CONTEXT.md#ahmads-slack-updates) after meaningful project work and when material blockers arise.
- Dated verification notes and previous chat summaries are historical evidence. Recheck live sources before relying on permissions, statuses, CI results or policy approval. A proposed policy becomes applicable only after its required human approval and merge into main.
- Record material decisions, blockers and verification evidence in the task, PR, ADR or reviewed documentation. Keep credentials, OAuth codes and account-link identifiers out of shared context.
- These files provide reusable context when loaded; they do not create universal cross-chat memory, continuous synchronization or a background agent. If access is unavailable, state what could not be refreshed.

## Technical decisions are evidence-led

The initial frontend, backend, database, cloud provider and AI architecture are **undecided**. Do not treat familiarity or model preference as evidence. For substantial decisions:
- Read Jira SCRUM-126, relevant requirements, constraints and existing ADRs.
- Define measurable decision criteria and at least two credible options; include a do-less or simpler alternative when appropriate.
- Research maintainability, reliability, security, costs, deployment, offline operation, fit with the team and integration constraints.
- Prototype uncertain assumptions when affordable; include reproducible observations, not invented benchmarks.
- Draft a short ADR with options, trade-offs, evidence, risks and a recommendation.
- Request human approval before adopting stack, paid services, data storage architecture, product scope, significant security changes or production operations.
- Reevaluate decisions when material evidence changes. Do not reopen settled decisions without an explicit trigger.

Use docs/architecture/DECISION_PROTOCOL.md and ADR_TEMPLATE.md. Agents can make small, reversible local implementation decisions within the approved architecture.

## Product non-negotiables to consider

These are research/vision requirements to validate, not proof they have been implemented:
- Preserve fast, simple staff workflows, including one-touch kitchen interactions and clear station/allergen details.
- Guests should be able to browse/order without mandatory app installation or forced account creation.
- Assess Lebanese operations: intermittent connectivity, USD/LBP, Arabic/English, and potential local integrations. Offline actions must be explicitly scoped with conflict handling.
- Protect restaurant, employee and guest data; design tenant isolation, role-based permissions, audit trails and deletion/export paths. Never expose secrets or real customer data in examples or logs.
- Explain AI claims with verifiable input records and assumptions. If data are insufficient, say so. Keep money and core accounting calculations deterministic.
- Humans approve consequential actions: publishing prices/promotions, sending disputes, financial changes, purchases and production releases.
- Do not create employee ranking, unconsented guest profiles or automatic demand-responsive repricing.

Do not confuse *development assistants* (Claude/ChatGPT helping this team) with the *restaurant product's runtime AI features*.

## Collaboration and scope

Team: Ahmad (GitHub Ahmad860187, Claude/ChatGPT), Sidra (sidrasmadi, Claude), Sleiman (koumaira, Claude), Theana (theanamansour, ChatGPT). Verify access before requesting reviews; dated observations are in docs/collaboration/SETUP_VERIFICATION.md.

- Jira site: https://fyp-ai-restaurant-manager.atlassian.net ; project key: SCRUM. Jira is the sole task backlog. Do **not** recreate tickets in GitHub Issues.
- One task owner and one active writer per branch. Always identify the Jira key and acceptance criteria before implementing.
- Work on a focused branch based on current main, such as feature/SCRUM-129-api-contract. Never push to main or modify another person's branch.
- PRs target main, contain the Jira key and canonical issue URL, explain change/tests/risks, and link an ADR when making an architectural decision.
- One independent automated AI review gate evaluates each ready PR against the latest commit and available evidence. A passing AI gate plus required CI/checks authorizes the trusted automation to merge without a per-PR human approval. An agent must not impersonate a human GitHub review. Human acceptance of Jira Done and consequential product or deployment decisions remain separate.
- Record reusable findings in the PR, Jira issue, ADR or docs; private AI chat histories are not a shared source of truth.
- Protect working trees and uncommitted files. Do not reset, force-push, delete work or rewrite unrelated files without explicit authorization.

## Routine Jira status updates (after team approval)

Once this policy is merged, the **assigned task owner's** authorized Claude/ChatGPT assistant may perform only the following routine Jira transitions during a human-initiated session explicitly working on that task, provided it has Jira write access:

- **To Do → In Progress:** The assigned owner has started the task. Check the current assignee, ticket acceptance criteria, dependencies and approved ADRs; record an accurate start/progress note.
- **In Progress → In Review:** The task has reviewable output and an identified independent human reviewer. For code tasks, the Jira-linked PR must be **ready for review (not draft)**, with tests, risks and limitations reported; for non-code tasks, provide a linked reviewable artifact.
- **In Review → In Progress:** The owner is actively addressing review feedback. Record the reason for returning the task to implementation.

Before each transition, re-read the live Jira issue and verify its key, assignee, current status, evidence and allowed workflow transition. Use the Jira transition API rather than pretending a GitHub notification changed Jira. Log what changed and why. If the assigned owner, evidence, permissions, reviewer or transition is unclear, **do not change the issue: ask the owner**.

**Human authority remains mandatory** for moving issues to or out of **Done**, accepting task outcomes, changing Jira scope, priority, estimate, assignee or sprint, re-opening completed work, approving architectural/product decisions and production deployment. Routine PR review and merge are delegated to the trusted automated gate once configured and passing. A passing check or merged PR never automatically means Done. Do not bulk-change historical statuses or perform status updates on other owners' tasks.

**These are permissions for an assistant invoked by a teammate, not a background agent or automatic GitHub/Jira/Slack automation.** A draft PR is normally still In Progress; do not transition it to In Review merely because it exists. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Verification and safety

Before claiming completion: run applicable local tests, lint/typechecks/contract checks and CI; report the **commands and observed results**, or state that they were not run. The dependency-free governance check is:

    python -m unittest discover -s tests -v

Application foundation checks are:

    cd backend
    python -m ruff format --check .
    python -m ruff check .
    python -m pytest

    cd frontend
    npm run format
    npm run lint
    npm test
    npm run build

These commands verify the proposed SCRUM-127 foundation. They do not make ADR-0001 accepted or prove the restaurant workflow is implemented.

No paid cloud services, production deploys, external messages, Jira scope changes, or secret-bearing operations without separate authorization. The narrowly scoped routine status transitions above are pre-authorized only after this policy is approved. Use least privilege, synthetic data and development fixtures. Security/privacy decisions must be documented and reviewed.

## Handoff and completion

1. State the Jira key, goal, constraints, dependencies and unresolved assumptions.
2. If the approach is uncertain, deliver research/ADR first, with an explicit approval checkpoint.
3. Implement on an isolated branch, run checks and open a focused PR.
4. An independent AI review gate inspects the latest PR diff and emits a pass/fail decision with actionable findings. CI is checked separately.
5. Author and their assistant address findings and repeat checks after each push.
6. The trusted workflow merges automatically only after a passing AI review and all protected-branch checks. Do not represent this as a human approval.
7. Human confirms Jira acceptance criteria and moves the issue to Done. Merged code alone is not business/product acceptance; an authorized assistant may make only the earlier routine transitions.

## AI-assisted planning for future sprints

Before creating or changing future sprints, follow [the sprint planning protocol](docs/collaboration/SPRINT_PLANNING.md). Assistants may inspect Jira, product evidence, approved ADRs, delivery history and dependencies and **propose** an ordered sprint candidate list. A designated **human Product Owner** decides backlog priority; the whole development team confirms feasible scope, capacity and owners. An AI proposal alone never authorizes creating, reordering, assigning, transitioning or moving Jira issues into a sprint.

## Team communication and PR fix handoffs

**Activation gate:** This Slack handoff protocol is proposed in SCRUM-135 and is **not active on a PR branch or until the policy PR has been approved and merged into `main`**. Before that point, follow the existing approved communication rules; merely reading this proposed text grants no new permission to send messages. After activation, follow [GitHub review → Slack handoff protocol](docs/collaboration/REVIEW_HANDOFF.md). Put verified, actionable technical findings on the PR first, then, during a human-initiated review with authorized Slack access and communication permission, @mention the responsible teammate in `#all-fyp-resto` with a concise blocker or review request and exact GitHub link. GitHub notifications are not autonomous AI reviews; avoid duplicate alerts. The PR author fixes their branch, requests re-review, and a human reviewer decides approval. Never invent findings or claim a Slack message was sent without confirmation.
