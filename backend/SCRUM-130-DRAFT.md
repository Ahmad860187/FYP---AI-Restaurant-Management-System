# SCRUM-130: dependency-independent draft

Jira: https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-130

This is a partial, unmerged slice authorized by Theana. It originally stacked on
PR #3 and now includes main `846a800` after PR #3 and PR #11 merged. PR #10 targets
main; only this document, the validator and its tests differ from that main.
ADR-0001 is recorded Accepted on main, with H6b explicitly deferred and unmet.
This slice does not complete SCRUM-130's persistent menu/order acceptance criteria.

## Implemented boundary

`app/order_validation.py` is pure Python with no framework or database imports.
It rejects an empty order, nonpositive/noninteger quantities (including booleans),
and unknown/unavailable menu references. It returns immutable lines only when the
entire candidate passes. Tests use synthetic menu flags; these are not seed data.
Non-string references produce an internal validation failure before map lookup,
including unhashable values. No parsing, trimming or identifier coercion occurs.
Only the boolean `True` means available; malformed flags fail closed as unavailable.
These guards protect the temporary input boundary, not an agreed public schema.

`OrderLine`, the `Mapping[str, bool]` menu snapshot and `ValidationReason` are
**temporary internal interfaces**, not public JSON, identifiers, API error codes,
database columns or a repository abstraction. The module is not connected to the
FastAPI app. The caller is trusted to supply constructed lines and a correctly
scoped authoritative menu snapshot. It is not a raw JSON parser or an authorization
boundary. The string references impose no UUID/integer format, and the map must
never come from a client's availability claims.

The positive-integer quantity check is a provisional basic-order invariant for
this slice. There is no maximum, stock reservation, duplicate merging/rejection,
pricing, tax, currency conversion, money rounding or kitchen-status policy.
Repeated references retain their input order; the agreed contract must settle
their eventual handling. Internal first-failure order and zero-based indexes are
not a promised public error format.

Ahmad's [review of the initial slice](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/10#issuecomment-6253104768)
notes that frontend PR #9 provisionally aggregates duplicates and caps quantity at
20. This validator preserves duplicates and sets no cap. SCRUM-129 must settle
that difference before integration; do not silently adopt either draft's policy.

## Adaptation when dependencies land

| Dependency / owner | Required integration and verification |
| --- | --- |
| SCRUM-128 / Sidra | Map actual menu identifiers and availability semantics into the validator, or replace its temporary inputs. Load persistent, restaurant-scoped data; implement transactions for orders/items and station associations using Sidra's models/migrations. Recheck availability under the agreed transaction/concurrency strategy; this snapshot neither locks nor reserves anything. Add real database tests for persistence, rollback and scoped lookup. |
| SCRUM-129 / Ahmad | Map the agreed request shapes and identifiers to internal lines; align quantities, duplicates, limits and validation ordering with the reviewed contract. Translate internal failures into the agreed public status/error responses. Implement menu retrieval/order routes only after agreement and add contract/API tests. |
| Pricing / cross-owner agreement | Derive authoritative prices and exact totals on the server using the agreed schema/contract and deterministic decimal rules. This slice deliberately computes no money and accepts no client prices. |
| PR #3 / ADR-0001 | Both foundation and acceptance follow-up PR #11 are merged into main. Preserve inherited startup/health behavior and the accepted H6b deferral. The ADR still calls for Sidra's repository-visible confirmation of the private decision; the inspected PR #11 timeline shows Ahmad's approval but no Sidra confirmation. Human owners should reconcile that evidence; this slice does not alter the ADR or claim confirmation. No offline delivery or idempotent persistence is claimed here. |
| SCRUM-132 / Sleiman | Supply integrated endpoints and persistent fixtures for the later end-to-end menu-to-order verification; these unit tests do not demonstrate that flow. |

## Verification

From `backend/`, using the dependencies pinned in `pyproject.toml`:

```text
python -m ruff format --check .
python -m ruff check .
python -m pytest
```

From the repository root:

```text
python -B -m unittest discover -s tests -v
git diff --check
```

SCRUM-130 remains In Progress. PR #10 was externally marked ready before this
update; this work preserves that state without claiming full task acceptance.
Human review, schema/contract integration and remaining acceptance criteria are
outstanding. Do not merge, activate AI services or change branch protections.
