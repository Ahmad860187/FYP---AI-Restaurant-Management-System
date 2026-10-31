# SCRUM-37 — one-touch item state and time recording

Owner: Sleiman Koumaira (`koumaira`); explicitly requested by Theana.

Depends on SCRUM-48 -> SCRUM-21 -> SCRUM-36. One touch advances queued to
preparing, ready, then served, without a dialog. Server times/history persist;
duplicate taps are blocked while saving. Offline or stale views pause actions;
ambiguous failures trigger reconciliation rather than queueing offline writes.
View-only accounts cannot act; backend kitchen.update remains authoritative.

The authenticated route's transaction is preserved through a service savepoint,
committed before publishing the station-scoped change. Duplicate target requests
do not add status history. Database and browser tests verify the full sequence.

Review this task against feature/SCRUM-36-station-display. All PRs target main;
merge in dependency order. Do not mark Jira Done before independent review/merge.
Physical 12 mm control sizing and two-metre readability still require a real
kitchen device. See KITCHEN_WORKFLOW.md for combined behavior and limitations.
