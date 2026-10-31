# SCRUM-36 — selected-station display

Owner: Sleiman Koumaira (`koumaira`); requested by Theana.

Depends on SCRUM-48 and SCRUM-21. The display shows only the selected station,
oldest first, with notes/allergens and large item names. Switching stations hides
old lines immediately. WebSocket notices trigger authoritative REST refreshes;
one-second reconciliation recovers missed notices. Offline/stale state is visible.
Status mutation controls are deliberately supplied by the separate SCRUM-37 PR.

Queue freshness expires three seconds after the last successful REST response,
even if the browser and WebSocket still report connected. Queue requests have a
five-second deadline, abort on timeout or view cleanup, and release the refresh
lock so polling can recover. Responses arriving after the deadline are ignored.
Only a successful reconciliation restores the up-to-date indicator.

Primary controls use at least 12 CSS mm; item names use 28 px. Physical control
measurement and two-metre readability still need the intended kitchen display.
Browser checks measure dispatch under three seconds locally and station isolation.
No scheduled course deadlines, offline dispatch or staff-to-station assignments.

English, Arabic and French labels and chosen-language ticket times follow the
interface language introduced on main by #28. The regression covers Arabic RTL
and French labels and both timestamp formatting calls.

One-second reconciliation is retained deliberately: the optional 15–30 second
live polling suggestion would normally expire the three-second REST freshness
window. A live socket alone is not proof that queue state is current.

The former combined PR #24 is superseded by #25, #26 and #27.
Review this task against feature/SCRUM-21-station-dispatch; all PRs target main.
