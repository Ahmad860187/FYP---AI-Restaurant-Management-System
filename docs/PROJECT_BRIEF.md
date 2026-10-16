# Working project brief — source-derived, not a final PRD

**Source:** Team's 59-page September 2026 report, *AI Restaurant Management Software: Product Vision and Market Analysis* (EECE 501). The full uploaded report is maintained outside this repository as of this governance bootstrap. This summary must not silently supersede its source, advisor feedback or Jira acceptance criteria.

## Why this product exists

A proposed cloud-based restaurant-management and customer-experience product linking guest interactions, operations, recorded business data and actionable intelligence. The market research observes that conventional POS, inventory, reservation and analytics features already exist in mature competing products. Differentiation is therefore a hypothesis to validate, not a claim proven by adding an AI chat box.

The distinctive intelligence loop proposed in the report is:

    Detect → Explain → Recommend → Act → Measure → Learn

The manager approves consequential actions; the system should subsequently measure real outcomes and provide supporting evidence. The proposed system may work alongside an incumbent POS through authorized data imports/integrations rather than forcing immediate replacement.

## Customers, operators and market constraints

Potential roles include owner, general manager, floor supervisor, chef, kitchen cook, waiter, cashier, storekeeper and guest. Different tasks demand different interfaces.

- Kitchen workflow must minimize touches/typing; the source includes explicit interaction-time acceptance criteria.
- Customers should not have to install a mobile app or create an account to place an ordinary guest order.
- The Lebanese-market analysis considers offline operation, USD/LBP, Arabic/English (French to validate), and local integrations. Offline processing is **bounded**: order capture, kitchen dispatch, printing and cash handling; card authorization and globally consistent operations should not be silently queued offline.
- Allergen/special-modifier display affects safety. Preserve clear, validated fields and avoid speculative AI-generated allergen claims.
- Employee, guest and restaurant-financial data require access control, fairness, purpose limitation and deletion/export safeguards.
- Findings must carry source records and assumptions; if evidence is insufficient, show unavailable rather than an invented number.

## Product candidates; not approved MVP commitments

The report describes guest experience recovery/root-cause analysis, what-if simulation, waste-to-sales, migration copilot, margin leak detection, prep/waste intelligence, supplier invoice capture and other candidates. They require user research, feasibility checks, data access and prioritization. Do not implement all feature-register items merely because they were listed.

The business opportunity is still being validated against restaurant feedback. Recommend one credible entry customer/use case and a measurable wedge based on evidence, not an exhaustive "all-in-one" backlog.

## First engineering milestone already in Jira

The seven foundation tasks tagged sprint-1 are SCRUM-126 through SCRUM-132:
- 126: architecture/technology decision (Sidra)
- 127: application skeleton (Theana)
- 128: ordering database/migrations (Sidra)
- 129: menu/order/kitchen API contract (Ahmad)
- 130: backend menu/order flow (Theana)
- 131: frontend foundation (Ahmad)
- 132: end-to-end menu-to-order verification (Sleiman)

As of October 16, these tickets were To Do. Stack and runtime design are not chosen. Do not describe any application or prototype as current repository code.

## Research acceptance principles

Use real stakeholder observations where available. Example report acceptance criteria include: correctly dispatching ordered items to kitchen stations, fast waiter entry, readable station displays, evidence-backed managerial insights and an auditable import that flags uncertain data. Preserve the original specific acceptance criteria in the Jira tickets or source report rather than generalizing them away.

This document describes **research context**; decisions require an approved ADR and scoped Jira implementation work.
