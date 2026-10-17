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
- Another human teammate reviews the latest PR revision. Agents may analyze code and suggest comments, but never approve as a human, merge on their own, mark Jira Done, or claim manual acceptance.
- Record reusable findings in the PR, Jira issue, ADR or docs; private AI chat histories are not a shared source of truth.
- Protect working trees and uncommitted files. Do not reset, force-push, delete work or rewrite unrelated files without explicit authorization.

## Verification and safety

Before claiming completion: run applicable local tests, lint/typechecks/contract checks and CI; report the **commands and observed results**, or state that they were not run. For this foundation only, the dependency-free governance check is:

    python -m unittest discover -s tests -v

Do not invent production CI/test commands while the app stack is undecided. After architecture approval, amend this policy with actual commands and environments.

No paid cloud services, production deploys, external messages, changes to Jira scope/status, or secret-bearing operations without separate authorization. Use least privilege, synthetic data and development fixtures. Security/privacy decisions must be documented and reviewed.

## Handoff and completion

1. State the Jira key, goal, constraints, dependencies and unresolved assumptions.
2. If the approach is uncertain, deliver research/ADR first, with an explicit approval checkpoint.
3. Implement on an isolated branch, run checks and open a focused PR.
4. Reviewer (human and optionally their own AI assistant) leaves actionable findings on the PR.
5. Author and their assistant address findings and repeat checks.
6. Independent human approves. Merge only via the agreed protected-branch process.
7. Human confirms Jira acceptance criteria and updates Jira. Merged code alone is not business/product acceptance.
