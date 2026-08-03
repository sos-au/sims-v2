# Decision 030: Default Assignable Leaf Under Seva Area

Status: Accepted
Date: 2026-08-03
Owner: Lead developer
Approvers: Product, Seva Operations, QA
Related: Decisions 003, 019 and 029; Specs 02 and 06
Approval evidence: User directed implementation of the recommended default-leaf
approach on 2026-08-03 (auto-create same-named sub-area when creating an area).

## Decision Requested

Settle whether every seva area must have an assignable sub-area leaf, and what
happens when an administrator creates a depth-1 area with no real sub-split.

## Recommendation

Keep the category → area → sub-area taxonomy (depth 0/1/2). **Assignable
targets for `seva`, `seva_demand` and allocation filters are depth-2 leaves.**

When a depth-1 **area** is created and has no active children, automatically
create one depth-2 **leaf** with the **same display name**. This mirrors v1
`Seva_Area_Detail` rows that always carried both Seva Area and Seva Sub Area
(often with a duplicated name when there was no real split).

Do **not** invent meaningful sub-teams. Real sub-areas (e.g. Inside Ushering)
remain explicit admin creates under the area. When real children exist, the
same-named default leaf may be deactivated so assignments do not double-count.

## Rules

- Creating a **category** (depth 0) does not auto-create areas.
- Creating an **area** (depth 1) always ensures an active same-named leaf (depth 2)
  in the same transaction when none exists.
- Creating a **sub-area** (depth 2) under an area does not create further children.
- UI pickers collapse `Area · Area` to a single **Area** label when the leaf name
  equals its parent area name.
- Existing terminal depth-1 rows (seed/legacy gaps) are backfilled with a default
  leaf; FKs that pointed at the terminal area (`seva`, `seva_demand`, waitlist
  restrictions, attendance optional area, rotation proposal area fields) remapped
  to the new leaf. Category (depth 0) and rotation category roots are untouched.
- Demand/assignment validators treat depth-2 as the primary assignable leaf;
  terminal depth-1 remains accepted only as a transitional compatibility path
  until backfill has run.

## Consequences

- Cascading category / area / sub-area filters stay meaningful.
- New areas are immediately assignable without a forgotten sub-area step.
- Pickers must hide redundant same-name duplication.
- Fixture and migration paths must create or backfill default leaves.

## Defer

- Auto-deactivating the default leaf when the first differently named child is
  added (operators may do this manually for now).
- Forcing every historical duplicate-name leaf to merge.
