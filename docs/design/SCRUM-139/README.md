# SCRUM-139: UI before and after

Real browser captures taken on 15 November 2026, using the same desktop browser viewport, English, light appearance and synthetic menu data. Before: main commit `3fd4eb6`, served separately on port 5174. After: the working UI in PR #45, served on port 5173. No mockups or image retouching. Staff-only pages are captured signed out; no credentials or private staff records appear.

## New order

Removed duplicate Menu/New order navigation, demo profile and filler copy. Increased readable type, simplified page hierarchy, widened menu search, compacted dish artwork and aligned price footers. The old Menu route and new New order route represent the same ordering workflow.

Before:
![Original ordering screen](before-order.jpg)

After:
![Updated ordering screen](after-order.jpg)

## Kitchen

Replaced promotional headings with an operational title. Added consistent panel padding, clear vertical spacing and a compact sign-in action.

Before:
![Original signed-out kitchen](before-kitchen.jpg)

After:
![Updated signed-out kitchen](after-kitchen.jpg)

## Bills

Aligned the signed-out gate with Kitchen and applied the same typography, panel inset and action sizing.

Before:
![Original signed-out bills](before-bills.jpg)

After:
![Updated signed-out bills](after-bills.jpg)

## Staff access

Applied consistent panel padding, label/input spacing, readable type and button sizing.

Before:
![Original staff sign-in](before-staff.jpg)

After:
![Updated staff sign-in](after-staff.jpg)

## Verification scope

These comparisons provide the before/after issue record requested by SCRUM-139 AC1. They are desktop light-mode evidence, not proof of every responsive breakpoint, RTL, dark-mode contrast, keyboard flow or signed-in permission/payment state. Those checks remain part of review and CI; the ticket is not declared Done by this document.
