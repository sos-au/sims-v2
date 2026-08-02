# Rotation and Final Roster

Status: Approved
Primary scope label: parity/enhancement
Target phase: v1 parity plus v2 improvement
Approval evidence: User approved Spec 09 defaults on 2026-08-02; Tour EOI remains
a separate cycle type with its own source and eligibility contracts.
Retirement gate: current approved rotation contract remains until Decision 028 is
Accepted and AV-03-03 is `RETIREMENT_ACTIVE`; planned leave remains separate waitlist data.

## Outcome

Centre coordinators can run an annual rotation cycle from proposal generation
through lead feedback, decisions, waitlist intake, finalisation and distribution
of an authoritative roster.

## Implementation Status

- Implemented today: partial rotation, waitlist intake and roster/export workflows.
- Specified but not implemented: complete versioned cycle finalisation, workbook
  reconciliation and authoritative event-allocation integration.
- Known gap: Tour EOI is planned as a separate cycle type and is not yet an
  implemented source for rotation or allocation records.

## Retained v2 Improvements

- Centre-scoped rotation cycles.
- Proposal actions: KEEP, ROTATE, NEW, DISCONTINUE and approved removal action.
- Kanban/table/split board views.
- Lead feedback import/export workbook workflow.
- Waitlist intake into a cycle.
- Final roster export and row numbering.
- Proposal history and confirmation states.
- Master Tour EOI and event-allocation workflows may consume the same reviewed
  roster/allocation artefact contracts, but remain a separate cycle type with
  their own source snapshots and eligibility rules.

## Invariants

- Cycle, proposal, member, sevadar, waitlist and seva-area centres agree.
- A member cannot have duplicate proposals in one cycle.
- Finalised proposals cannot mutate through ordinary draft actions.
- Final roster includes only confirmed/final records according to explicit policy.
- Workbook imports are bounded, validated, idempotent and produce unmatched report.
- Concurrent finalisation cannot produce duplicate assignments or partial roster.
- Every final roster artefact records cycle, version, actor and generation time.

## UX

- Board filters match cycle category and areas.
- Draft, feedback, finalised and complete states are visibly distinct.
- Actions explain consequences and support keyboard/table fallback.
- Upload accepts only supported workbook formats and displays row errors.
- Final export preview states exactly which records will be included.
- Profile navigation preserves cycle, board view and filters.

## Acceptance

- [ ] Existing v2 waitlist/rotation workflows remain functional after schema changes.
- [ ] All proposal actions have decision-table tests and safe rendering metadata.
- [ ] Cross-centre related-record validation passes.
- [ ] Final export excludes drafts and is reproducible from versioned data.
- [ ] Import limits, malformed rows, duplicates and partial failure are tested.
- [ ] Concurrency and rollback tests prove no partial final roster.
- [ ] Role/centre permissions are tested on every mutation and export.

## Plan

1. Freeze current improved workflow as contract tests.
2. Harden proposal ownership and action metadata.
3. Add explicit cycle state machine and finalisation transaction.
4. Add versioned workbook import/export service.
5. Add final roster artefact/audit lifecycle.
6. Run independent workflow and centre-isolation QA.
