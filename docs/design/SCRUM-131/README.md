# SCRUM-131: original frontend design

> Historical design record for the original preview. The live API integration and
> repeatable Sprint 1 demo now live in [SPRINT1_DEMO.md](../../collaboration/SPRINT1_DEMO.md).

Status: **draft for team review**, 2026-10-18. [Jira SCRUM-131](https://fyp-ai-restaurant-manager.atlassian.net/browse/SCRUM-131).

Ahmad explicitly replaced the missing stakeholder-prototype dependency with a request to design the frontend from scratch. This is the resulting interactive implementation proposal. “Mise” and “Maison & Olive” are provisional design names, not approved product branding or a real restaurant connection.

## Design and scope

The workspace uses warm ivory, sage and forest green, serif page headings, restrained borders and original vector food illustrations. All fonts use the local system stack; illustrations and icons are repository source with no external requests or asset licensing dependency.

- Menu: eight synthetic dishes, category/search filters, availability and sample allergen labels.
- Order entry: dine-in/takeaway, sample table choice, capped quantities, remove/decrement actions, note and integer-cent USD subtotal.
- Review: a native modal with keyboard dismissal, focus restoration and an explicit statement that nothing was sent or charged.
- Kitchen: a clearly labelled placeholder for the later station workflow.
- Narrow layouts: compact navigation, two-column menu, stacked order panel and a shortcut to reach the order.

The routes are `/#/menu`, `/#/orders/new` and `/#/kitchen`. The empty hash opens the menu; unknown routes show a recovery link. Hash routing keeps static preview hosting simple without choosing a new routing dependency. The in-memory draft survives route changes within the mounted app and resets on refresh; no order or note is persisted or transmitted.

## Code boundaries

- `frontend/src/data/sampleMenu.ts`: synthetic fixtures, not a live API response.
- `frontend/src/domain/menu.ts`: display-domain types and deterministic draft calculations; currency/quantity limits are provisional UI decisions.
- `frontend/src/components/`: reusable icons, original food art and order-review dialog.
- `frontend/src/App.tsx`: route-aware workspace and interaction state.
- `frontend/src/styles.css`: shared visual styles and responsive layouts.

Backend prices, availability, order validation and money totals must be authoritative when SCRUM-129/130 integration is implemented. The UI subtotal is a preview, not an accounting record. Empty sample allergen arrays mean “not listed in sample”, never a verified allergen-free claim. Authentication, tax, charges, modifiers, real restaurant selection and offline synchronization remain outside this implementation.

## Dependencies and decisions

This branch includes the reviewed PR #3 scaffold, synchronized through `3c4a0ad6a8db25da4f81ba5b8214c51283872d2d`, and main at `ca539a2972d376bc462441c43e93567d7ee4e43f`. Its README retains the current rollout-policy link, startup instructions and frontend preview notes. Theana's branch was not edited. This draft must be reconciled after PR #3 lands, especially if it is squash-merged.

Ahmad explicitly delegated the Option A selection to his assistant; the selection and H6b deferral are [recorded on PR #2](https://github.com/Ahmad860187/FYP---AI-Restaurant-Management-System/pull/2#issuecomment-6249857464). PR #2 has merged, but ADR-0001 on main still says Proposed / Not yet accepted. The decision owner must reconcile the acceptance record, including explicit team acceptance of H6b. Keep this PR draft until the architecture and scaffold dependencies are resolved. Theana and Sidra are proposed independent reviewers.

SCRUM-129's prototype-alignment criterion needs reconciliation against this newly proposed frontend flow during contract review. No API contract or backend behavior is established by the sample fixture types.

## Run and verify

Use Node 24 LTS and the repository startup instructions. In `frontend/`: `npm ci`, then `npm run dev`. The preview is at `http://localhost:5173`.

Automated checks run on October 18 with Node 24.22.0:

- `npm run format`: formatting check.
- `npm run lint`: ESLint with zero warnings.
- `npm test`: seven tests covering filters/empty states, cart totals/removal, availability, takeaway, direct/unknown routes, decimal arithmetic and quantity bounds.
- `npm run build`: TypeScript and production Vite/PWA build.
- `python -B -m unittest discover -s tests -v`: 21 current governance tests with Python 3.12.14.

Browser checks used an isolated headless Edge session, not the user's existing browser profile: 1440, 1024, 768, 390 and 320 CSS-pixel widths; no horizontal overflow; unavailable item; two-item $11.00 subtotal; note in review; native modal/Escape/focus restoration; route draft preservation; takeaway; category/search reset; no uncaught page errors. Screenshots were visually inspected. This is not an accessibility certification or a measured restaurant workflow performance claim.

Review manually: add hummus and mint lemonade, change quantities, enter a note, choose takeaway, review and close with Escape; switch to Kitchen and back; filter to Drinks and try an unmatched search; repeat at phone width. Check keyboard focus and the mobile order shortcut.

## Screenshots

[Desktop menu](desktop-menu.png) · [Order review](order-review.png) · [Mobile order](mobile-order.png) · [Kitchen placeholder](kitchen.png)

![Desktop menu and draft order](desktop-menu.png)

## Review completion still required

Confirm the visual direction, navigation labels, supported devices, branding and workflow with the team. Finalize the API contract and real backend integration separately. Arabic/RTL, full accessibility review, authentication and offline restaurant behavior are not claimed by this first design. No PR has been independently approved or merged by this assistant, and this task is not Done.
