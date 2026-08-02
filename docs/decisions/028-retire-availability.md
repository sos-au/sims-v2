# Decision 028: Retire Sevadar Availability

Status: Review
Date: 2026-08-02
Owner: Lead developer
Approvers: Product, Centre Operations, Architecture, Privacy, QA
Related: Decisions 003, 024 and 025
Approval evidence: Pending named approver review.

Acceptance gate: if accepted, update PAR-007 and its implementation gates before
retirement work starts. Decision 003 remains the governing disposition framework.

## Decision Requested

Retire sevadar weekday availability from SIMS v2 target scope. Do not develop,
extend, expose or use availability as operational data, eligibility input, waitlist
filter, rotation criterion, tour criterion, report field or fixture requirement.

## Reason

Availability UI and data path were created unintentionally by an agent while
backfilling data from the old Django app. Previous developer confirms this is not a
required v2 capability. Existing UI therefore presents an unsupported workflow and
creates false product scope.

## Alternatives and Consequences

- Keep weekday availability: rejected. This preserves an unintended workflow, keeps
  false v2 scope and makes old backfill data look authoritative.
- Remove rows immediately: rejected. This can destroy migration evidence, prevent
  reconciliation and make privacy/accountability review impossible.
- Replace availability with willingness or scheduling: deferred. This needs a
  separate product decision, data model, retention rule and approval.
- Retire through a bounded forward migration: selected. This removes operational
  scope while preserving evidence, recovery and audit controls.

## Migration Impact and Open Risks

- Existing v2 backfill rows need count/hash reconciliation and controlled disposal;
  Lead developer owns inventory and Migration/Privacy owners approve disposal.
- Old app instances may continue writes during cutover; Platform owner must stop and
  verify them before schema/data migration.
- Historical archives may be accessible through normal import paths; Security owner
  must enforce restricted archive access and import-deny tests.
- Downstream selectors or reports may retain stale fields; QA owner must record the
  reference sweep and negative test evidence.

## Communication

After acceptance, Product and Centre Operations record communication to affected
coordinators and implementation owners. Record decision link, audience, date and
acknowledgement evidence with final approval evidence.

## Decision

- Remove availability section, fields, API request/response handling, persistence,
  migration writes, filters, selectors, reports and fixture rows from v2 target
  implementation.
- Do not use old Django availability data to infer eligibility, allocation, waitlist,
  rotation or Tour outcomes. Existing source rows remain migration evidence only
  until reconciliation and approved disposal.
- Remove availability from current and planned team, waitlist, rotation and Tour
  journeys. Replace no rule with a hidden fallback or inferred value.
- Existing v2 rows created by unintended backfill are not authoritative. Retirement
  package must inventory counts, quarantine/reconcile source references, remove
  operational reads/writes and clean rows through an approved forward migration.
  No destructive manual database edits.
- Existing user-facing availability controls must be removed. No new availability
  data can be entered after retirement cutover. Historical migration evidence may be
  retained outside operational profile data under migration/privacy retention rules.

## Boundaries

- Skills, certificates, attendance history, effective seva assignments and explicit
  team requirements remain valid selection inputs where their governing specs allow.
- A person's future willingness or schedule is not represented by availability.
  Any future scheduling need requires a separate approved decision and data model.
- Waitlist planned leave remains a separate existing waitlist record and is not an
  availability replacement. This retirement does not remove planned-leave workflow.
- Archive schemas, historical review notes and old Django source may mention
  availability as historical evidence. Protected migration evidence has named owner,
  restricted access, retention/hold policy, content digest and import deny guard. It
  does not authorise v2 implementation or normal fixture/seed import.

## Migration and Retirement Contract

1. Stop old app instances, freeze availability writes, verify zero active writers and
   a rejected write probe, then record source/target counts and hashes.
2. Inventory API fields, frontend controls, selectors, reports, fixtures, migrations
   and downstream references.
3. Reconcile unintended rows to source evidence. Quarantine ambiguous rows; never
   treat them as person identity or assignment evidence.
4. Deploy retirement guard first: remove UI/API/profile/report reads and reject new
   availability writes. Stop old app instances before schema/data change.
5. Deploy forward migration removing operational availability data and constraints
   only after all Plan 24 handoffs reach `RETIREMENT_ACTIVE`, with immutable
   per-consumer digests, named owner sign-offs, approved backup/recovery evidence and
   disposal approval.
6. Prove no current route, contract or fixture recreates availability.
7. Verify rotation, waitlist, Tour, allocation, reports and profile flows without
   availability input.

## Acceptance Evidence

- Product, Centre Operations, Architecture, Privacy and QA approvals confirm no
  availability workflow is required; approval references are recorded.

## Post-Acceptance Implementation Evidence

- Profile has no availability tab, section, input or search filter.
- Backend has no availability request/response field, route/service selector,
  operational table or new migration write.
- PAR-007 is `Retire`, with owner, reason, migration impact and communication record.
- Waitlist, rotation, Tour and ordinary allocation acceptance tests do not depend on
  availability.
- Unintended backfill rows have count/hash reconciliation, quarantine/disposal
  evidence and tested recovery.
- Archive references are clearly labelled historical and cannot be imported by normal
  seed/migration paths.
- Archive evidence has a named custodian, restricted-ACL test, access-audit sample,
  retention/legal-hold record, disposal approval/certificate and import-deny test.
