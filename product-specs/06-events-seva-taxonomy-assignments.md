# Events, Seva Taxonomy and Assignments

Status: Draft
Primary scope label: parity/enhancement
Target phase: v1 parity

## Outcome

Administrators define events and hierarchical seva areas. Coordinators create,
assign, update, finish and report seva without inconsistent centre/event/area
relationships.

## Scope

- Event type and event CRUD with centre/date/status.
- Category -> area -> sub-area taxonomy.
- Seva assignment with role, dates, status and optional context.
- Member/sevadar eligibility and certificate requirements.
- Assignment history and conflict warnings.
- Cross-field validation for status, start date, end date and completion state.
- Guided correction path for inconsistent data rather than silent field rewrites.

## Invariants

- Event, seva area and assignment centre relationships agree.
- A sevadar cannot have conflicting active assignments under configured rules.
- Finished/cancelled assignments are immutable except through correction workflow.
- Only selectable leaf taxonomy values can be assigned.
- Deactivated taxonomy values remain readable in history.
- Related IDs are checked against the parent event/cycle centre.
- A past end date cannot coexist with an active state unless an explicit correction
  or exception state is used.
- A future end date is valid only where the configured state machine defines an
  active-until date; otherwise the operator must choose the correct state.
- Date/status rules are enforced by the API service as well as the UI.

## UX

- Separate staged taxonomy pickers; never one concatenated unfiltered dropdown.
- Event context visible in assignment forms.
- Conflict and missing-certificate warnings before save.
- Field-level validation explains contradictory dates/statuses and preserves
  entered values for correction.
- Bulk assignment has preview, validation and partial-failure report.
- Assignment history shows actor, time, previous and new state.

## Acceptance

- [ ] Full event admin workflow exists.
- [ ] Taxonomy CRUD and hierarchy validation pass.
- [ ] Cross-centre event/area/sevadar combinations are rejected.
- [ ] Assignment state transition table is exhaustive.
- [ ] Invalid status/date combinations are rejected with stable field errors.
- [ ] Future scheduled end dates and past completed end dates have distinct,
  tested state transitions.
- [ ] Search supports area, event, role, availability and certificate criteria.
- [ ] Bulk actions are bounded, idempotent and report partial failures.

## Plan

1. Harden centre and hierarchy constraints.
2. Define assignment state/date transition table and correction states.
3. Add event admin service/API/UI.
4. Move assignment mutations to services with field-level validation.
5. Add eligibility/conflict query services.
6. Add state, policy, migration and concurrency tests.
