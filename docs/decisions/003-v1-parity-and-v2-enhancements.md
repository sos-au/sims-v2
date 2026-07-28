# Decision 003: v1 Parity and v2 Enhancements

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product owner, Centre representatives, QA
Accepted: 2026-07-29 user approval with Spec 00 and Plans 16/17/18.

## Decision Requested

Define v1 parity as the retirement gate, while retaining waitlist and rotation
as accepted v2 enhancements where their contracts are stronger than v1.

## Proposed Direction

- Every v1 feature receives `Keep`, `Defer`, `Retire` or `Replace` disposition.
- `Keep` requires observable parity acceptance tests, not matching table names.
- `Replace` requires v2 acceptance plus regression coverage for important v1
  outcomes.
- Waitlist retains contact-attempt history, caller assignment, planned leave,
  filters, pagination and remove/restore lifecycle.
- Rotation retains cycle/proposal workflow, board/table views, lead feedback,
  waitlist intake and final roster exports, with stronger centre validation,
  history and audit.
- No feature is removed silently; `Retire` requires owner, reason, migration
  impact and user communication.
