# Evidence-first decision protocol

## Why

Our agents may research and recommend solutions, but cannot determine the "best" architecture without concrete requirements and empirical trade-offs. Jira SCRUM-126 begins the application-architecture decision; current technology choices are unapproved.

## Classify the decision

- **Local/reversible** (naming, routine implementation under established conventions): task owner can decide and document briefly.
- **Cross-component or long-lived** (stack, database, tenancy, offline consistency model, AI architecture, cloud, auth, payment design): draft an ADR; require at least one independent reviewer and explicit team decision before implementation.
- **Consequential** (production deployment, paid services, real data, integrations, customer-facing pricing/promotion, external communications): obtain specific human authorization and security/privacy review.

## Research sequence

1. Frame user problem, measurable requirements, exclusions and business assumptions; link Jira and product-vision source sections.
2. Name at least two credible technology alternatives plus a simpler option when available. Include "not yet" when it avoids premature commitment.
3. Propose criteria **before** scoring. Typical dimensions: domain correctness, offline capabilities, developer productivity, maintainability, security/tenant isolation, scalability, hosting cost, team familiarity, vendor lock-in and deployment risk.
4. Separate hard gates from scored preferences. Never trade away a necessary requirement for a high score elsewhere. Explain and justify weights; change them only with a reason.
5. Collect attributable evidence (official documentation, compatibility checks, benchmarks with methodology, small spikes, team capability, cost estimates). List assumptions and missing evidence.
6. Run a bounded proof of concept when alternatives have uncertain decisive risks; attach code/tests/results.
7. Produce an ADR using ADR_TEMPLATE.md: recommendation, consequences, rejected options, confidence, decision owner and reevaluation triggers.
8. Human review and approval. Approved ADRs constrain subsequent work; a new ADR can supersede one with clear migration costs and evidence.

## SCRUM-126 research tasks to propose, not decide yet

- Web/guest UI vs staff/kitchen interfaces; accessibility, device choices and offline requirements.
- Backend architecture and API contracts; real-time dispatch and order correctness.
- Storage consistency, migrations, financial precision, tenant isolation and auditing.
- Offline reconciliation boundaries for limited critical operations.
- AI methods: deterministic analytics vs forecasting/LLMs; data provenance and approval.
- Deployment, observability, security, cost and actual team skill constraints.

## What good evidence looks like

Avoid untestable statements like "X is most scalable." State expected workload, test method, observed results, cost model and applicability. Compare using the same workload, document versions and resource limits, and admit missing data.

No stack is selected by this document.
