# Technical decisions

Use an architecture decision record (ADR) for changes that affect several parts
of the system or would be difficult to reverse. Examples include the application
stack, database, authentication, offline support, payments and deployment.

Routine implementation choices can stay in the Jira ticket or PR description.

## Propose a decision

1. Describe the problem, requirements and limits. Link the Jira ticket and relevant
   product requirements.
2. Compare practical options, including a simpler approach where possible. Explain
   the cost, maintenance, security and compatibility trade-offs.
3. Support the comparison with documentation, test results or a small prototype.
   Separate measured results from assumptions and list unanswered questions.
4. Write the recommendation using [ADR_TEMPLATE.md](ADR_TEMPLATE.md). Name the
   decision owner and explain when the decision should be reconsidered.

## Review and agree

A teammate reviews the proposal. The team agrees on changes that affect shared
architecture, scope or costs. Record the decision, date, reviewers and remaining
risks in the ADR before implementing the change.

Deployments, paid services, new integrations and use of personal data also require
the team's agreement and the relevant security and privacy checks.

## Keep the record current

Follow accepted ADRs during development. If requirements change, propose an update
or a replacement ADR and explain the migration work. Keep earlier decisions linked
so the team can understand why the design changed.

Use [ADR-0001](ADR-0001-application-stack.md) for the accepted application stack and
offline scope. Each ADR records its own status; this guide does not select a stack.

## Evidence and explicit approval

Set evaluation criteria before scoring options. Separate hard requirements from preferences, and compare benchmarks using the same workload. Decisions involving real data, customer-facing pricing or promotions, or external communications require explicit human sign-off.
