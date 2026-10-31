# SCRUM-36 — selected-station display

Owner: Sleiman Koumaira (`koumaira`); requested by Theana.

Depends on SCRUM-48 and SCRUM-21. The display shows only the selected station,
oldest first, with notes/allergens and large item names. Switching stations hides
old lines immediately. WebSocket notices trigger authoritative REST refreshes;
one-second reconciliation recovers missed notices. Offline/stale state is visible.
Status mutation controls are deliberately supplied by the separate SCRUM-37 PR.

Primary controls use at least 12 CSS mm; item names use 28 px. Physical control
measurement and two-metre readability still need the intended kitchen display.
Browser checks measure dispatch under three seconds locally and station isolation.
No scheduled course deadlines, offline dispatch or staff-to-station assignments.

The former combined PR #24 is preserved until replacement PRs are published.
Review this task against feature/SCRUM-21-station-dispatch; all PRs target main.
