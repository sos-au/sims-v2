# Waitlist Workflow

Status: Draft
Retirement dependency: Decision 028 and AV-03-03 `RETIREMENT_ACTIVE` remove
availability criterion; planned leave remains separate waitlist data and is not retired.
Primary scope label: parity/enhancement
Target phase: v1 parity plus v2 improvement

## Outcome

Coordinators can manage typed waitlists, queue position, eligibility,
caller ownership and contact history from one centre-scoped
workflow, then safely promote eligible people into seva or rotation.

## Retained v2 Improvements

- Separate waitlist type and entry records.
- Contact-attempt history with method, outcome, actor and time.
- Assigned callers and bulk caller assignment.
- Planned leave and eligibility filters.
- Pagination and search.
- Remove/restore lifecycle instead of destructive deletion.
- Direct intake into rotation with explicit review.

## Invariants

- One valid active queue position per entry/type/centre policy.
- Removed, declined or already allocated entries cannot enter rotation silently.
- Caller assignment is centre-scoped and auditable.
- Contact attempts cannot be edited without correction evidence.
- Queue changes are transactional and preserve ordering rules.
- Waitlist member/family/sevadar relationships are centre-validated.

## UX

- Filter by type, status, planned leave, age, area, caller and contact state. After
  Decision 028 and AV-03-03 `RETIREMENT_ACTIVE`, availability is retired and must not
  be recreated as waitlist criterion.
- Show queue position and next action clearly.
- Contact log supports quick entry with required method/outcome.
- Bulk actions preview affected records and return per-row results.
- Promotion flow shows conflicts and required confirmation.

## Acceptance

- [ ] v1 queue outcomes pass parity tests.
- [ ] All retained v2 improvements have API/UI regression tests.
- [ ] Contact count is derived from authoritative attempts, not note parsing.
- [ ] Cross-centre reads/writes are denied.
- [ ] Remove/restore preserves history and cannot duplicate active entries.
- [ ] Rotation intake rejects invalid status, centre and eligibility combinations.
- [ ] Exports are filtered, bounded and audited.

## Plan

1. Add explicit queue state/position service and constraints.
2. Harden contact-attempt and caller services.
3. Add eligibility and promotion validation.
4. Add bulk operation transaction/reporting contract.
5. Add service/API/browser/concurrency tests.
