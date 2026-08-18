# Centre-Scoped Profile and Check-in Operations

Status: Active
Owner: Lead developer
Approvers: Product, Security, Privacy, Centre Operations, QA
Date: 2026-07-27
Authority/spec: [Spec 01](../../product-specs/01-identity-access.md),
[Spec 02](../../product-specs/02-centres-reference-data.md),
[Spec 03](../../product-specs/03-community-members-families.md),
[Spec 04](../../product-specs/04-sevadar-lifecycle.md),
[Spec 07](../../product-specs/07-attendance-qr.md),
[Spec 11](../../product-specs/11-data-import-migration.md),
[Spec 16](../../product-specs/16-user-facing-identifiers.md),
[Decision 005](../../decisions/005-user-facing-identifiers.md),
[Decision 012](../../decisions/012-centre-topology-and-gated-check-in.md),
[Decision 017](../../decisions/017-site-scope-placement-and-external-ids.md),
[Decision 018](../../decisions/018-audit-writer-and-database-enforcement.md),
[Decision 020](../../decisions/020-legacy-identifiers-and-compact-file-locators.md),
[Decision 022](../../decisions/022-attendance-intake-reconciliation-and-temporary-cards.md)
Scope label: security/migration
Approval evidence: Decision 022 and all four packages approved for implementation by
project direction on 2026-08-19.
Feature branch: `feat/implement-plan-07`

Retirement gate: Plan 07 cannot remove availability profile paths until Decision 028
is Accepted and AV-02-07 is `RETIREMENT_ACTIVE`
(`evidence/retirement/plan-24-availability-retirement-active.json`).

Decisions 005, 012, 017, 018 and 020 are Accepted. Decision 022 is approved for this
implementation and governs Package 3 state, bounds and retention.

## Purpose

One centre-scoped operational path: profile lookup, centre config, certificate-gated check-in, durable attendance-intake reconciliation.

## Progress

- [ ] Authorities approved; Plans 01, 02 profile/migration, 10, 12 Package 1, 15
  handoffs accepted.
- [ ] Red centre/profile/check-in/intake baselines captured.
- [ ] Packages 1, 2 and 4 backend changes done with focused evidence.
- [ ] Package 3 backend/API/UI implementation and migration/browser evidence done.
- [ ] Independent QA/rerun and Plan 13 handoff done.

## Discoveries

- Identity, alias, audit schemas have separate owners; this plan consumes them.
- Generic attendance intake reusable by Tour EOI but authoritative here.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Own attendance-intake/reconciliation schema here. | Avoid Plan 12/13 overlap. | Plan 13 reuses contract, does not recreate it. |
| 2026-07-27 | Consume site-placement keys from Plan 12 Package 1. | Keep schema foundation separate from operational UX. | Plan 07 cannot start Package 1 early. |
| 2026-07-28 | Consume Plan 02 profile/address migration. | Avoid Member/Sevadar/address schema overlap. | Plan 07 owns scoped visibility and verification only. |

## Non-goals

- Principal/session/auth, external-alias/QR, audit-journal schema.
- Physical card batches/media, Tour-specific EOI/allocation, final integrity freeze.
- Automatic fuzzy merge, cross-centre access by default, frontend-only authority.

## Context and Contracts

- Consume Plan 01 principal/session, Plan 02 profile/address migration, Plan 12 site
  placement, Plan 15 aliases/QR, Plan 10 audit interfaces. No table/model duplication.
- Plan 07 owns attendance-import batch/intake/candidate/reconciliation/temporary-subject/temporary-card-assignment domain schema and APIs from Decision 022.
- Package 3 owns first-class gate intake: search, provisional-subject creation,
  temporary stock/on-demand card assignment, optional atomic check-in, return/revoke
  and link/promote handoff. It must not create dummy permanent profiles or media.
- Plan 08 owns generated-output/template persistence. Package 3 consumes its renderer;
  single-card on-demand output may use approved Plan 08 template. Batch paper-sheet
  output requires approved Plan 22 profile/transform handoff. Plan 07 owns temporary
  assignment/output-attempt linkage, not render adapter.
- Every route uses Pydantic request model, checks requested/selected centre plus
  every related entity ID. Parent assignments inherit active satellite scope by
  default; narrower/deny policy is explicit. Local and hosted scope policies are
  tested separately.
- Bulk/fuzzy/temporary-card state, bounds, retention, replay follow Decision 022.

## Ordered Packages

### Package 1: Profile Visibility and Centre Context

Prerequisite: Plans 01/02 profile handoff/12 Package 1/15. Allowed current paths:
`app/services/people_search.py`, scoped selectors, related Pydantic routes/schemas,
frontend member/sevadar pages and centre context; no Member/Sevadar/address migration
or auth/site-placement/alias table edits. First red:
`uv run --env-file .env.test pytest app/tests/test_profile_scope.py -q` fails hosted/
local visibility, home/operational-centre, parent/satellite inheritance and
duplicate-review cases. Handoff: API/client diff, two-centre matrix, selected-
centre entry and browser access evidence.

- Verify Plan 02 handoff proves Member canonical birth year/current occupation across
  member, sevadar and waitlist routes, frozen duplicate Sevadar writes, mismatch
  report and no column drop.
- Consume Plan 02 owned-address fanout counts/hashes. Test route owner isolation; do
  not add address migration, street-address fields or capture UI in this package.

### Package 2: Centre Configuration and Certificate Gates

Prerequisite: Package 1. Allowed centre/reference/certificate policy service/routes/
UI/tests; no auth/QR/audit tables. First red: `uv run --env-file .env.test pytest
app/tests/test_centre_topology.py app/tests/test_checkin_gates.py -q` fails cycle,
deactivation, parent/satellite scope, selected entry centre, missing/expired/waiver
and manual-vs-QR parity.
Handoff: topology/policy version, route matrix, blocked/allowed audit evidence.

### Package 3: Attendance Intake Reconciliation

Prerequisite: Packages 1/2, accepted Decision 022 and Plan 08 generated-output/template
handoff for on-demand mode. Owned new paths:
`app/models/attendance_intake.py`, `app/services/attendance_reconciliation.py`,
`app/api/routes/attendance_intake.py`, migrations/tests and reconciliation UI.
No Tour-specific EOI tables. First red: `uv run --env-file .env.test pytest
app/tests/test_attendance_reconciliation.py -q` fails revision/tombstone, bounded
chunk/fence/cancel/replay, temporary-card nonce/return races, atomic issue-only and
issue-and-check-in bind-failure/retry/concurrency, unknown-field/template,
link/promote/merge and retention cases. Handoff: schema/
state contract, migration counts, Plan 13 interface and operator browser evidence.

- CSV attendance staging stores the supplied export columns. Candidate matching uses
  first name, last name, phone and optional email; publication records check-in and
  check-out times, with nullable check-out when source data has no timestamp.
  Other supplied columns remain source evidence and are not attendance fields.

- Define versioned table-driven check-in/check-out outcomes across permanent/
  temporary/no subject, current session state, manual/QR/import path, duplicate/
  concurrent request and blocked/inactive/certificate-gate state. No-subject import
  quarantines with zero attendance/session effects. Assert response, event/reversal/
  quarantine effects and final active-session count.
- Add typed `issue_only` and `issue_and_check_in` commands. Search candidates first;
  bind reviewed existing permanent/temporary target, or create provisional subject
  with null unknown identity fields only after candidate override; bind stock or
  generated paper card; request approved temporary template output through Plan 08
  handoff; record generation/physical result separately; compare-and-swap revisions.
- Add link-existing, promote-new and Spec 03 merge handoffs preserving original
  temporary subject/card/attendance evidence and one reporting projection.
- Record product-reported Melbourne pilot as unverified requirement evidence. Before
  pilot success claim, capture immutable dates/operators/counts/defects/rollback and
  named sign-off. Repository evidence uses redacted operator references and immutable
  off-repository approval reference/hash; never copy live personal data.

### Package 4: Cross-Centre Authorisation Sweep

Prerequisite: Packages 1-3. Allowed affected route/service/tests only; no schema.
First red: `uv run --env-file .env.test pytest app/tests/test_centre_authorisation.py
-q` fails mismatched member/family/assignment/rotation/intake/card/file/export IDs.
Handoff: route/body-ID inventory, allowed/denied matrix, zero unresolved paths.

## Concrete Steps

1. Approve authorities; accept dependency handoffs; create branch and red baselines.
2. Set plan `Active`; implement one package/PR at a time in owned paths.
3. Run package migration/API/client/browser gates; update progress after handoff.
4. Give Plan 13 immutable attendance-intake contract; give Plan 12 schema revisions.
5. Run independent QA on immutable SHA; fix findings, rerun full required suite.

## Validation

- Guard: `uv run --env-file .env.test python -m app.cli verify-test-database` proves disposable SQLite, rejects dev URL/`db.sqlite3`.
- Backend: targeted package commands, `.env.test` migration/full pytest, ruff/mypy; zero warnings/unexpected skips.
- Frontend: `npm ci`, lint/type/test/build; local/hosted two-centre browser matrix.
- Runtime: root Compose, real-cookie auth, manual/QR gate parity, temporary
  issue-and-check-in plus link/promote/merge flow and output retry, 5,000-row intake
  job with 250-row atomic chunks, crash/fence/cancel/replay, retention boundaries.
- Profile/attendance matrices: canonical person fields, owner-isolated addresses and
  exhaustive check-in/check-out truth table pass under duplicate/concurrent attempts.
- Independent QA binds target SHA, migration head, browser/report evidence.

## Recovery

Stop at package boundary. Freeze intake/check-in writes before target snapshot/migration; record start/end revisions, encrypted backup, counts/hashes. If writes must continue, journal every post-backup delta for verified replay. On mismatch: keep freeze, restore verified backup, replay/reconcile deltas and applied chunk decisions, then prove counts/hashes + previous route/scope matrix before reopening. Revision-only downgrade is not data recovery. Never delete raw rows/card history or fake permanent identity. Revoke temporary credentials if scope/secret exposed.

## Artefacts and Interfaces

Schema/API/client diffs, topology/scope matrices, intake manifests/state outcomes,
temporary-card template/atomic gate/promotion evidence, pilot report,
migration/restore reports, browser traces, QA report.

## Final Evidence

Approved authorities, exact paths/commands/results, migration counts/hashes, centre/route matrices, intake/temporary-card/browser evidence, QA disposition, skipped checks, residual risk.
