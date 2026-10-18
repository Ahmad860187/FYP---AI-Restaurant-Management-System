# SCRUM-130: partial contract-aligned validation

Jira: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-130

This branch starts from main `bc8bbfb`, including merged PR #12 (SCRUM-129).
ADR-0001 is Accepted, with full offline kitchen dispatch/printing/cash (H6b)
deferred and unmet. PR #13 (SCRUM-128) is still unmerged at the dependency
inspection, head `4944c8c`, with changes requested for contract alignment.
This is a partial draft, not completion of the menu-to-order backend flow.

## Implemented boundary

`app.order_validation.validate_order` now accepts the agreed `OrderCreate`
request models. The merged schemas enforce the dine-in/takeaway variants, UUID
identifiers, quantity 1-99, 1-50 lines, notes, and rejection of client prices.
The old temporary string-reference/quantity types have been removed.

Menu checks run after schema validation. Every unknown or unavailable line
produces an `ErrorDetail` at `["body", "lines", i, "menu_item_id"]`, preserving
duplicate occurrences and request order. The existing `ApiError` handler renders
HTTP 422 with the agreed `{code, message, details}` envelope. Mixed failures use
the first failing line's code for the envelope and the specific reason on every
detail. This is a deterministic adapter choice within the agreed codes, documented
for review; clients should inspect all details for a mixed order.

The UUID-to-boolean menu snapshot remains a **temporary internal seam**. It must
come from authoritative, restaurant-scoped data when integration is possible.
Only boolean True means available; no client-supplied flags, prices, global
lookup, database models or in-memory order store have been introduced.
The validator reads inputs without modifying the request or snapshot.

Tests exercise the existing handler and route parameter types through an isolated
test-only `/validate` harness. That route is not registered in the production app.
Its 204 response means validation passed, not that an order was created.
Reusing a key in the harness after a rejected candidate proves no side effect in
validation; it does not establish persisted retry/idempotency behavior.

## Acceptance criteria and remaining blockers

| SCRUM-130 criterion | Current evidence / work remaining |
| --- | --- |
| Health confirms the service runs | Existing root/health tests pass; no replacement endpoint added. |
| Retrieve seeded menu through the API | Blocked by PR #13: integrate persistent categories, prices, availability, sort order and allergen data after its reviewed schema lands. Production GET menu remains the agreed 501 stub. |
| Valid order and items stored and verifiable | Blocked by PR #13: implement one transaction for restaurant-scoped lookup, server Decimal prices/totals, numbering, order/items, initial station and allergen snapshots, and initial status events. No persistence implemented in this slice. |
| Invalid/unavailable items produce defined validation responses | Shared schema validation plus aggregate domain failures tested with the agreed envelope. Production order route is not wired to the validator yet; it still returns 501 after schema validation. |
| Automated success/validation tests | Pure validation, mixed/repeated failures, input preservation, schema-first error aggregation and existing health/contract tests run. PostgreSQL persistence, rollback, scoped-query and duplicate-retry tests remain blocked. |

PR #13 needs the contract-alignment revisions already requested on GitHub:
restaurant menu currency/timezone; categories and sort order; channel/table label;
required idempotency key/request hash; business-day numbering; notes/allergen
snapshots and the agreed statuses. Those models/migrations/seed changes belong
to Sidra. This branch does not edit or copy her unmerged work.

After PR #13 is reviewed and merged:
1. Refresh main and inspect the actual models, migrations and seed interfaces.
2. Replace the temporary menu snapshot with restaurant-scoped persistent queries.
   Recheck availability within the agreed transaction/concurrency strategy.
3. Use server Decimal prices and restaurant menu currency; snapshot names, prices,
   allergens and station assignment. Keep repeated lines separate.
4. Implement idempotency using the validated canonical request and schema's unique
   restaurant/key constraint: 201 create, 200 identical replay with current order
   state, 409 different body, and no consumed key after 422. Handle concurrent retries.
5. Add menu/order behavior to the existing agreed routes, not new public shapes.
   Implement no frontend integration or full kitchen workflow in SCRUM-130.
6. Run migrations and real PostgreSQL persistence, restaurant-isolation,
   invalid/unavailable-item, rollback and duplicate/concurrent-retry tests before
   claiming those criteria are met.

## Verification

From `backend/` with the existing development environment:

```text
python -m ruff format --check .
python -m ruff check .
python -m pytest
python -m pip check
```

From the root:

```text
python -B -m unittest discover -s tests -v
git diff --check
```

The contract snapshots must remain unchanged. No PostgreSQL tests exist on this
branch yet; database/persistence/Compose checks are not run and must not be
reported as passed. Keep the PR draft and SCRUM-130 In Progress while blocked.
Independent human review is required; do not approve, merge or move Jira to Done.
