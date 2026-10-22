# AI-assisted sprint planning protocol

**Scope:** Planning future Jira SCRUM sprints for the FYP restaurant management product. This document is a proposed team operating policy until merged; it does not commit Sprint 2 or Sprint 3 to any particular features.

## Decision rights

- **Human Product Owner:** The team explicitly designates one person to own backlog ordering, product priorities, stakeholder trade-offs and the sprint goal proposal. If no Product Owner has been named, ask the team; do not assume the repository owner fills this role.
- **Whole human development team:** Determines achievable sprint scope from actual capacity, estimates, skills, dependencies, known defects, reviews and other university obligations. Agrees on the sprint goal, assignments and review owners.
- **Claude / ChatGPT assistants:** Research, inspect Jira and GitHub evidence, detect dependencies, explain trade-offs, draft candidate sprint plans and record unknowns. They do not decide product value, create binding commitments or silently modify Jira.
- **Advisor / stakeholders:** Provide feedback and validate requirements where relevant; their feedback is evidence, not a substitute for a recorded team decision.

## Inputs and sources of truth

Read the current Jira SCRUM backlog (epics, stories, priority, status, estimates, acceptance criteria and existing sprint assignments), approved ADRs, Product Vision and Market Analysis, [product discovery loop](../product/DISCOVERY_LOOP.md), architecture constraints, code/CI state, and results from the current sprint.

Distinguish **verified** evidence from hypotheses. Treat the Product Vision as a research baseline rather than a fully approved MVP. Reconcile feature-ID inconsistencies through [traceability](../TRACEABILITY.md), not by guessing. Respect Jira issue ownership and current team decisions.

## End-of-sprint review (human-led, agent-prepared)

1. Gather actual completed and accepted work, unmerged PRs, observed test results, incidents, user/stakeholder feedback and unfinished tasks. Do not infer Done from a passing check or merged PR.
2. Inspect unresolved blockers and risks, especially order correctness, tenant isolation, privacy, offline behavior, payments and menu/kitchen workflow constraints.
3. Explain why items remain unfinished and whether to carry them over, split them or return them to the ordered backlog. A human decides Jira sprint changes.
4. Record a short retrospective: what worked, what slowed the team and which process improvements will be tried next sprint.

## Prepare the next sprint proposal

1. Define one **demonstrable sprint outcome** in user/business terms, with an observable completion test and explicit non-goals (for example, a reliable menu-to-kitchen vertical slice, **not** a predetermined sprint commitment).
2. Build a dependency-aware shortlist from the **existing Jira backlog**. Include prerequisite architecture/API/data tasks and avoid planning dependent work ahead of unresolved decisions.
3. Explain each candidate using a consistent, transparent comparison: user/stakeholder value and urgency; risk reduction and learning value; dependencies/unblocking; effort/complexity; readiness of acceptance criteria; data/security and offline implications; confidence in each estimate. Do not fabricate customer demand, velocity, dates or story points.
4. Compare at least two reasonable scoped plans (including a smaller/safer option). Surface uncertainty, blockers, a capacity buffer and work to defer. Do not optimize only for raw story-point totals.
5. The **Product Owner orders** the backlog and confirms product scope and priority. The development team challenges feasibility, decomposes stories, agrees on estimates if used, identifies owners and independent reviewers and chooses a feasible sprint goal/scope. If they disagree, record the disagreement and seek a decision.
6. **Only after explicit human approval**, an authorized team member (or an agent expressly instructed for that plan) may create the sprint or modify Jira ranking, sprint assignments, issue ownership, estimates or scope; log the approved plan and references. Do not automatically edit these fields merely because an AI recommendation exists.

## Required planning output

A reviewable proposal (Jira/linked doc or PR) must contain:

- Proposed sprint goal, measurable demonstration/acceptance and exclusions.
- Ranked candidate Jira keys with concise why-now rationale, dependencies and evidence/confidence.
- Estimate/complexity and named owner/reviewer **proposals**, constrained by availability.
- Carry-over work, risks, assumptions, unanswered questions and explicit deferred items.
- At least one smaller alternative if delivery risk is high.
- Decision log: who approved backlog order, who confirmed sprint scope, date, and any disagreements.
- Link to the final approved Jira sprint. Clearly label any unapproved plan **PROPOSED**.

## During the sprint

Agents follow the [Jira rules in AGENTS.md](../../AGENTS.md#jira): `start`, `open the PR`, fixing and — after a merge their human asked for — Done. Only humans change sprint commitment, scope, priority or estimates. A draft PR is not ready for review. Surface new risks early; propose a replan and request approval rather than reshuffling Jira.

## Sprint summary (end of sprint)

`sprint summary` produces two versions:

- **Short** — posted top-level in #all-fyp-resto: goal met or not, tickets done / carried over, notable risks, next sprint's proposed goal.
- **Detailed** — saved as `docs/sprints/sprint-N.md` in a small PR: every ticket with its PR and result, what slowed the team, retrospective notes, and the plan-vs-actual comparison.

At the next sprint review, compare the observed outcome with the prior plan. Adjust future estimates and priorities based on evidence, not agent confidence.

## Scope boundaries

AI assistants are **human-invoked collaborators**, not continuously running scrum masters. Slack/GitHub/Jira integration does not autonomously start them. Jira remains canonical for backlog and status; GitHub holds code, ADRs and PR reviews; Slack is a notification/discussion channel, not a replacement for decisions recorded in Jira/PRs.
