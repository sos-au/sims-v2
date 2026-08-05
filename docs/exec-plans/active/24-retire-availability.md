# Retire Sevadar Availability

Status: Active
Owner: Lead developer
Approvers: Product, Centre Operations, Architecture, Privacy, QA
Date: 2026-08-02
Authority/spec: [Decision 028](../../decisions/028-retire-availability.md),
[Decision 003](../../decisions/003-v1-parity-and-v2-enhancements.md),
[PAR-007 register](../../parity/v1-v2-register.md),
[Spec 04](../../product-specs/04-sevadar-lifecycle.md),
[Spec 06](../../product-specs/06-events-seva-taxonomy-assignments.md),
[Spec 08](../../product-specs/08-waitlist.md),
[Spec 09](../../product-specs/09-rotation-roster.md),
[Spec 10](../../product-specs/10-reports-exports.md),
[Spec 11](../../product-specs/11-data-import-migration.md),
[Spec 21](../../product-specs/21-tour-eoi-and-event-allocation.md),
[Plan 02](02-parity-core-and-migration.md),
[Plan 03](03-waitlist-rotation-hardening.md),
[Plan 07](07-profile-quality-centre-operations.md),
[Plan 08](08-media-documents-reporting-runtime.md),
[Plan 04](04-operational-parity.md),
[Plan 12](12-schema-foundation-and-reconciliation.md),
[Plan 13](13-tour-eoi-and-event-allocation.md),
[Plan 17](17-operational-demo-fixtures.md)
Scope label: retired/migration
Approval evidence: User confirmation is authoritative for v2 retirement on 2026-08-02,
after review of genuine v1 Django availability capability. Other developer's retirement
contract is corroborating input; frozen Django revision/workflow and row/hash artefacts
remain pending Package 1. Runtime removal still requires package evidence and QA.
User set Status Active on 2026-08-04 and directed Package 1 start after Plan 16
implementation merge (PR #69). Packages 1–2 merged via PR #71 on 2026-08-04.
Package 3 branch: feature/plan24-package3-downstream-handoffs (merged PR #72).
AV-01 freeze close-out branch: feature/plan24-av01-freeze-close.
Handoff acceptance branch: feature/plan24-handoffs-accepted (merged PR #74).
Cutover/drop branch: feature/plan24-retirement-active-drop.

## Purpose

Remove unintended availability scope from v2 profile and all downstream workflows
without losing migration evidence or changing unrelated profile data.

## Progress

- [x] Decision 028 accepted and v2 retirement decision recorded; retirement
  communication remains pending.
- [x] Availability source/target inventory, counts and hashes captured.
- [x] Red API/frontend/schema reference sweep captured.
- [x] Forward cleanup migration and route/UI removal complete.
- [x] Affected owner specs/plans accept no-dependency handoffs.
- [ ] Independent QA confirms no downstream dependency.

## Discoveries

- 2026-08-04 Package 1 started on `feature/plan24-retire-availability` from `main`
  (`1cf5222`). Prerequisites checked: Decision 028 `Accepted`; plan was `Approved`;
  Plan 16 Packages 1–3 + MFA UI merged to `main`. Plan 16 residual gates (password
  blocklist review, browser/e2e evidence) do not block Plan 24 inventory.
- Package 1 red baseline (paths still present):
  `uv run --locked --env-file .env.test pytest app/tests/test_availability_retirement.py -q`
  → 4 passed. Artefacts under `evidence/retirement/`. Fixture digest before removal:
  7 rows, SHA-256 `eca7e0849b0cce3d189e8dde5825c37f8e6152272e177b5e3230cf84feb852c4`.
- 2026-08-04 Package 2 runtime guard deployed (merged PR #71): removed
  `availability` from sevadar API schemas/detail/register/update (stale field →
  422), stopped fixture seed + payload validation deny, converted
  `migrate_availability.py` to import-deny, removed frontend create/edit chips and
  profile Availability tab. Table/model retained until forward cleanup after
  `RETIREMENT_ACTIVE`. Waitlist `is_available` / `wednesday_available` unchanged.
- 2026-08-04 Package 3 merged (PR #72): downstream sweep with zero
  `sevadar_availability` consumers; AV-02/03/04 → `READY`.
- 2026-08-04 AV-01 freeze close-out on `feature/plan24-av01-freeze-close`:
  lab zero-writer + rejected-write + archive import-deny + backup/recovery probe
  + schema inventory. Target availability count after demo seed = 0. Legacy live
  Django row/hash quarantined (no frozen `legacy_db.sqlite3` attached); import
  paths deny recreation. Suite:
  `uv run --locked --env-file .env.test pytest app/tests/test_availability_retirement.py -q`
  → 11 passed. Artefacts:
  `evidence/retirement/plan-24-availability-av01-freeze.json`,
  `evidence/retirement/plan-24-availability-recovery-manifest.json`.
  AV-01-02 and AV-01-12 → `READY`. `RETIREMENT_ACTIVE` not recorded; forward drop
  migration must not start until owners `ACCEPTED`.
- 2026-08-05 Owner `ACCEPTED` recorded for all ten AV-* handoffs on
  `feature/plan24-handoffs-accepted` (Lead developer as each plan's accepting
  owner, per user direction). Artefact:
  `evidence/retirement/plan-24-availability-handoff-acceptance.json`.
  Preparation authorised; `RETIREMENT_ACTIVE` still not recorded — drop migration
  remains blocked.
- 2026-08-05 User directed remaining Plan 24 tasks after PR #73/#74 merge.
  Recorded `RETIREMENT_ACTIVE` for all ten AV-* handoffs; applied Alembic
  `0056_drop_sevadar_availability` (drops table; `0002` remains archive evidence);
  removed `SevadarAvailability`/`Weekday` model and fixture expected count key.
  Suite:
  `uv run --locked --env-file .env.test pytest app/tests/test_availability_retirement.py app/tests/test_fixtures.py -q`
  → 21 passed. Artefacts:
  `evidence/retirement/plan-24-availability-retirement-active.json`,
  `evidence/retirement/plan-24-availability-qa.json`.
  Residual: retirement communication pending; legacy live Django hash remains
  quarantined.
- 2026-08-05 current-main review: `0056_drop_sevadar_availability` now refuses
  non-zero rows before dropping the table. Existing retirement evidence remains
  historical at its recorded SHA; Platform zero-writer attestation, current-main
  rerun and browser evidence are still required before final QA acceptance.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-04 | Start Plan 24 Package 1 inventory/red baseline without waiting for Plan 16 production evidence gates. | Decision 028 accepted; Packages 1–3 identity work merged; Package 1 is documentation/inventory only. | Runtime/schema removal still blocked on Package 2/3 + handoffs. |
| 2026-08-04 | Keep all AV-* handoffs at `BLOCKED` until freeze probes and digests are complete. | Plan contract forbids `READY` without immutable artefact path and accepting owner. | Consumers must not remove availability yet. |
| 2026-08-04 | Package 2 removes runtime API/UI/fixture/migrate writers before schema drop. | Plan orders guard before migration; drop waits on `RETIREMENT_ACTIVE`. | Table may still exist; operational paths fail closed. |
| 2026-08-04 | Package 3 marks AV-02/03/04 `READY` while AV-01 stays `BLOCKED`. | Downstream sweep digests complete; freeze/recovery gates for AV-01 incomplete. | Owners may `ACCEPTED` and prepare; no `RETIREMENT_ACTIVE` / drop yet. |
| 2026-08-04 | Quarantine missing live legacy Django availability hashes for AV-01 READY. | No frozen legacy DB in lab; v2 writers fail closed and target count is 0. | Live legacy hash remains Privacy/Migration follow-up; import-deny still enforced. |
| 2026-08-04 | Mark AV-01-02 and AV-01-12 `READY` after freeze probes. | Zero-writer/rejected-write/import-deny/backup/recovery/schema inventory evidenced. | Owners may `ACCEPTED`; drop still gated on `RETIREMENT_ACTIVE`. |
| 2026-08-05 | Record Lead developer `ACCEPTED` on all AV-* handoffs. | User directed owner acceptance; READY digests present for each handoff. | Preparation authorised; `RETIREMENT_ACTIVE` / drop still separate. |
| 2026-08-05 | Record `RETIREMENT_ACTIVE` and ship forward drop migration `0056`. | All handoffs ACCEPTED; Decision 028 Accepted; runtime/import-deny/backup gates evidenced; user directed remaining tasks. | Table/model removed; archive `0002` retained; communication residual. |

## Non-goals

- Adding replacement scheduling or willingness model.
- Changing skills, certificates, attendance, assignments, waitlist or rotation rules
  beyond removing availability input.
- Editing archive evidence or old Django source.

## Context and Contracts

- Old Django availability data is genuine v1 migration evidence only. User confirmed it
  must not move into v2. Current v2 availability rows/backfill are not operational
  authority and must be reconciled before disposal.
- Package 2 deploys runtime retirement guard before schema/data cleanup. Old app
  instances must stop before migration. Package 3 validates retirement requirements
  in Specs 06, 08, 09, 10, 11 and 21, then produces owner-plan handoffs for Plans
  02, 03, 04, 07, 08, 12, 13 and 17. Package 2 issues AV-01-02/12; Package 3
  issues AV-02-*/03-*/04-*. Plan 03 owns retained planned-leave behaviour. Plan 24
  is prerequisite; downstream plans consume its handoffs.
- Handoff contract: each consumer receives a bounded handoff ID, source revision,
  evidence-artefact digest, owning acceptor, acceptance timestamp and `BLOCKED` or
  `READY` state, then records `ACCEPTED` after consumer-owner review. Consumer
  implementation may prepare after `ACCEPTED`, but cannot remove availability before
  `RETIREMENT_ACTIVE`.
- `READY` records pre-change retirement scope, current references and owner test plan;
  `ACCEPTED` authorises preparation. `RETIREMENT_ACTIVE` requires accepted Decision
  028, runtime guard, immutable import-deny probe, backup/recovery and disposal gates;
  it authorises consumer removal. Post-change absence proof is final QA evidence.
- Dependency direction: Plan 24 produces the `READY` handoff and is prerequisite;
  downstream owner plans accept it and do not provide implementation handoffs back.

| Handoff | Consumer plan | Accepting owner | Required digest | State transition |
|---|---|---|---|---|
| AV-01-02 | Plan 02 | Plan 02 owner | zero-writer, rejected-write probe, source/target counts and hashes, source mapping, quarantine, backup/recovery and historical-archive import-deny plan; immutable probe digest, owner and UTC timestamp before activation | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-01-12 | Plan 12 | Plan 12 owner | schema retirement scope, current schema/table inventory, tested archive import-deny probe, migration/recovery manifest | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-02-02 | Plan 02 | Plan 02 owner | profile/API/schema retirement scope, current references and assignment-filter test plan | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-02-07 | Plan 07 | Plan 07 owner | profile retirement scope, current references and browser test plan | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-02-12 | Plan 12 | Plan 12 owner | schema retirement scope, current table/migration inventory and test plan | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-03-03 | Plan 03 | Plan 03 owner | waitlist/rotation scope, current criteria inventory and planned-leave boundary | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-04-04 | Plan 04 | Plan 04 owner | report retirement scope, current selectors/exports inventory and test plan | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-04-08 | Plan 08 | Plan 08 owner | report/runtime scope, current paths and retention test plan | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-04-13 | Plan 13 | Plan 13 owner | Tour retirement scope, current selectors/exports inventory and test plan | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
| AV-04-17 | Plan 17 | Plan 17 owner | fixture retirement scope, current payload/import paths and test plan | `BLOCKED -> READY -> ACCEPTED -> RETIREMENT_ACTIVE` |
- No normal seed, import, profile mutation, report or allocation path may recreate
  availability.
- Every cleanup is forward, bounded, audited and recoverable. No manual destructive
  SQL outside migration/reconciliation.

## Ordered Packages

### Package 1: Inventory and Freeze

Allowed: documentation, source/target inventory, tests and migration report. Stop old
app instances, verify zero active writers and prove a rejected write probe before
capturing counts. Capture all availability fields/routes/tables/fixtures and
consumers. First red:
`uv run --env-file .env.test pytest app/tests/test_availability_retirement.py -q`
proves current unintended paths exist. Handoff: zero-writer proof, counts, hashes,
source mapping and approved backup.

### Package 2: Runtime and Schema Removal

Allowed: owner-approved availability-only runtime guard and availability
model/schema/service/route/profile paths. Forward migration starts only after Package
3 handoffs reach `RETIREMENT_ACTIVE`. Package 1 completes
reconciliation and quarantine; then deploy guard before migration: remove availability
writes/reads/controls. First red tests prove stale API fields, UI section, seed rows
and direct-SQL table access fail closed. Handoffs AV-01-02 and AV-01-12 are the
pre-consumer migration/recovery gates.

### Package 3: Downstream Sweep and QA

Allowed: cross-module inventory and validation only. Waitlist, rotation, Tour,
allocation, reports and fixture owners remove references in their own modules after
the relevant Plan 24 handoff is `RETIREMENT_ACTIVE` by their owner. First red proves selectors
do not require or infer availability. Plan 24 records `RETIREMENT_ACTIVE` after cutover
gates; consumer plans remove paths only then, followed by independent QA final sweep.

## Concrete Steps

1. Record accepted Decision 028; stop old app instances, freeze availability writes,
   verify zero active writers and a rejected write probe.
2. Inventory source/target rows and all references before migration.
3. Capture red tests, backup/hash evidence, reconcile rows, quarantine ambiguity and
   create package branch.
4. Remove availability-only runtime paths and deploy retirement guard; stop old app
   instances.
5. Repeat zero-writer and rejected-write checks immediately before forward cleanup;
   require tested archive import-deny evidence, approved backup, tested
   restore/recovery evidence and disposal sign-off.
6. Record `RETIREMENT_ACTIVE` for each accepted handoff; consumer owners remove
   availability paths and record final diffs before migration.
7. Apply forward cleanup migration only after immutable per-consumer removal tests,
   owner sign-offs, handoff digests and all gates pass. Record named owner, UTC time,
   repository SHA and digest in immutable manifest.
8. Run repo-wide reference sweep; archive-only references must be labelled.
9. Run independent QA and full required rerun.

## Validation

- Test DB: disposable `.env.test` SQLite only; verify no development database access.
- Backend: migration upgrade, retirement tests, full pytest, ruff and mypy.
- Frontend: lint, typecheck, tests and build; profile browser evidence shows no
  availability tab/section/input.
- Reference sweep: no operational availability symbols in app routes, schemas,
  services, fixtures, CLI/scripts or migration revisions except retirement evidence.
  Explicitly fail closed for `apps/backend/scripts/migrate_availability.py`,
  `apps/backend/app/fixtures.py`, `apps/backend/fixtures/demo/operational.json`,
  `apps/backend/app/tests/test_fixtures.py`, `apps/backend/scripts/migrate_legacy.py`
  and all frontend profile import/write paths; import-deny tests must prove no row
  recreation. Immutable pre-retirement revision
  `apps/backend/app/alembic/versions/0002_sevadar_availability.py` remains labelled
  archive evidence; the sweep rejects active post-retirement creation/import paths.
- Recovery: restore backup, verify unrelated profile/assignment counts and rerun
  retirement migration idempotently. Verify source/archive hashes, quarantine/disposal
  results and app/schema version pair before reopening.

## Recovery

Stop at package boundary on count/hash mismatch. Restore verified backup or quarantine
cleanup output, preserve source evidence and block retirement cutover. Never recreate
availability UI or writes as a rollback convenience; rollback only the retirement
migration under approved recovery evidence.

## Artefacts and Interfaces

Inventory, counts/hashes, source mapping, backup/restore proof, migration revision,
API/client diff, browser evidence, reference-sweep report and QA report. Immutable
manifest: `evidence/retirement/plan-24-availability-manifest.json`; handoffs:
`evidence/retirement/plan-24-availability-handoffs.json`.

## Final Evidence

- Decision 028 Accepted; handoffs all `RETIREMENT_ACTIVE`
  (`evidence/retirement/plan-24-availability-retirement-active.json`).
- Commands/results: retirement + fixture suite 21 passed (see manifest/QA JSON).
- Cleanup: Alembic `0056_drop_sevadar_availability`; model/fixture/UI/API writers removed.
- Recovery: `evidence/retirement/plan-24-availability-recovery-manifest.json`.
- Import-deny + AV-01 freeze: `plan-24-availability-av01-freeze.json`.
- Downstream sweep: `plan-24-availability-reference-sweep.json`.
- QA: `plan-24-availability-qa.json` (residuals: coordinator communication pending;
  legacy live Django hash quarantined; browser e2e static-asserted only).
- Archive create revision `0002_sevadar_availability` remains labelled evidence.
