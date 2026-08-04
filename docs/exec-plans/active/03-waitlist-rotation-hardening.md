# Waitlist and Rotation Hardening

Status: Draft
Owner: Lead developer
Authority: `product-specs/08-waitlist.md`, `product-specs/09-rotation-roster.md`,
`decisions/028-retire-availability.md`

## Purpose

Treat existing waitlist and rotation work as valuable v2 product foundations,
freeze their improved workflows as contracts and harden data integrity before
building adjacent parity modules.

## Package 1: Contract Capture

- Capture current API/UI behaviour for waitlist and rotation.
- Do not remove availability unless Decision 028 is `Accepted` and `AV-03-03` is
  `RETIREMENT_ACTIVE`; then retain planned leave as separate waitlist data.
  As of 2026-08-05: `AV-03-03` is `ACCEPTED`
  (`evidence/retirement/plan-24-availability-handoff-acceptance.json`); removal
  still waits on `RETIREMENT_ACTIVE`.
- Add red tests for retained contact, caller, planned-leave, remove/restore,
  cycle, proposal, feedback and final-export outcomes.
- Record intentional deviations from v1.

## Package 2: Centre and State Integrity

- Validate all related member, sevadar, waitlist, cycle, event and area centres.
- Add explicit waitlist and rotation state machines.
- Reject invalid actions, duplicate proposals and cross-centre relationships.
- Keep history and corrections append-only where required.

## Package 3: Import/Export and Concurrency

- Bound workbook upload and parsing.
- Validate supported extension/content, row count and field lengths.
- Make intake/finalisation idempotent and transaction-safe.
- Prove concurrent finalisation has one result and safe retry.
- Ensure final roster excludes drafts and is versioned.

## Package 4: UX and QA

- Fix action metadata/rendering gaps.
- Gate controls by centre-scoped permission.
- Add loading/error/empty/retry/mobile/keyboard states.
- Independent QA reviews workflow, privacy, exports and cross-centre isolation.

## Exit Criteria

Waitlist and rotation retain current improved workflows, pass v1 outcome tests,
and have no unresolved P0/P1/P2 data-integrity or centre-isolation findings.
