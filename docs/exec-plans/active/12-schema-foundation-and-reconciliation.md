# Schema Foundation and Reconciliation

Status: Approved
Owner: Lead developer
Approvers: Architecture, Product, Migration, Security, QA
Date: 2026-07-27
Scope label: migration
Approval evidence: User approved Plan 12 on 2026-07-29; cross-centre integrity findings must be closed before dependent package handoffs.
Feature branch: feature/plan12-site-scope-foundation
Authority: [Specs 01-07](../../product-specs/README.md),
[Spec 11](../../product-specs/11-data-import-migration.md),
[Spec 12](../../product-specs/12-audit-history.md),
[Spec 16](../../product-specs/16-user-facing-identifiers.md),
[Spec 17](../../product-specs/17-qr-compatibility-security.md),
[Decision 002](../../decisions/002-database-and-local-deployment.md),
[Decision 005](../../decisions/005-user-facing-identifiers.md),
[Decision 011](../../decisions/011-media-storage-and-headshot-contract.md),
[Decision 017](../../decisions/017-site-scope-placement-and-external-ids.md),
[Decision 018](../../decisions/018-audit-writer-and-database-enforcement.md),
[Decision 019](../../decisions/019-schema-foundation-before-production.md),
[Decision 020](../../decisions/020-legacy-identifiers-and-compact-file-locators.md),
[Decision 022](../../decisions/022-attendance-intake-reconciliation-and-temporary-cards.md),
[Data/time](../../architecture/data-and-time.md),
[Tenancy/authorisation](../../architecture/tenancy-and-authorisation.md)

## Purpose

Close site, time, cross-cutting integrity/reconciliation gaps. Forward migrations, before production schema freeze.

Execution gate: availability-related schema and cleanup steps within Packages 2-4
remain blocked until Decision 028 is Accepted, Plan 24 provides `AV-01-12` and
`AV-02-12` in `READY` state, Plan 12 owner accepts both with evidence-artefact
digests, and both reach `RETIREMENT_ACTIVE`. Unrelated Plan 12 schema work keeps
existing approved authority. As of 2026-08-05 cutover: `AV-01-12` and `AV-02-12`
are `RETIREMENT_ACTIVE`; Plan 24 ships `0056_drop_sevadar_availability`
(`evidence/retirement/plan-24-availability-retirement-active.json`).

## Progress

- [x] Schema gaps + affected domains documented.
- [ ] Governing decisions accepted, affected specs approved.
- [ ] Per-package inventory/red migrations captured.
- [ ] Packages 1-4 done with reconciliation evidence.
- [ ] Independent QA/rerun done.
- [ ] Production-freeze handoff approved.

### Current handoff

As at 2026-08-04, merged work on `main` includes:

- `0049_updated_at_authority`: database-authoritative update timestamps.
- `0050_remove_attendance_day`: `business_day` is the only attendance day key.
- `0051_sangat_attendance_centre`: selected Sangat attendance centre was persisted
  and constrained to its event centre before `0094` removed that event link.
- `0094_sangat_attendance_drop_event`: Sangat headcounts are now unique per
  selected centre and date; parent operators may select authorised satellite
  centres while preserving the selected `centre_id`.
- `0052_seva_assignment_integrity`: seva assignment centre and event-type agreement
  is enforced for writes and parent-row changes.
- `0053_utc_datetime_authority`: instants use timezone-aware UTC storage and
  attendance migration/runtime paths use the UTC contract.

Each slice has SQLite migration, runtime and regression coverage. PR checks passed
for PRs 61-64 and 66, including backend, frontend, browser-runtime and repository
jobs. UTC conversion is complete for the merged SQLite profile. This evidence does
not close Plan 12.

Open gates remain: owner-plan handoffs, bounded reconciliation and signed data
evidence, independent QA against current merged SHA, and production-freeze handoff.
MySQL implementation and migration/runtime/backup-restore evidence remain deferred;
re-open that gate if hosted MySQL becomes an advertised profile. Plan 12 stays in
`active/` until these gates pass.

## Discoveries

- Decision 020 accepted the external-alias identifier amendment; Plan 12 now
  consumes the Plan 15 alias handoff instead of blocking on storage disposition.
- Package 1 foundation slice adds centre topology/timezone fields and effective
  role-placement lifecycle; domain-owner placement handoffs remain open.
- Generic file links, timestamps, audit enforcement need database/runtime proof, not model-only claims.
- SQLite and MySQL evidence = separate target profiles.
- UUIDv7 is the approved internal identity shape. Plan 12 must keep AuditBase
  primary-key defaults and high-write attendance insert-locality evidence on the
  schema-freeze checklist.

## Security Findings

- [x] `P12-AUTH-001` closed 2026-07-29: `apps/backend/app/api/routes/members.py::assign_family`
  must enforce member centre scope and reject assigning a member to a family in
  another or unscoped centre. Owner: member/family route package; Plan 12
  verifies the cross-centre integrity handoff.
- [x] `P12-AUTH-002` closed 2026-07-29: `apps/backend/app/api/routes/rotation.py::add_proposal`
  must verify the proposed member exists, is active, and belongs to the cycle's
  centre. Owner: rotation route package; Plan 12 verifies the integrity test and
  migration handoff.
- [x] Dependent Plans 08 and 15 may proceed past the authorization gate: all
  three findings are covered by `app/tests/test_route_authz.py` and `authz_client`.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-07-27 | Use forward migrations, not wholesale rewrite. | Preserve recognisable domain and rollback evidence. | Every package includes counts/checksums/recovery. |
| 2026-07-27 | Block identifier schema until Decision 020 resolves. | Decisions 005/020 specify different storage. | No premature alias migration. |
| 2026-08-04 | Defer MySQL implementation and evidence. | Current Plan 12 execution proceeds against SQLite; hosted-profile decision remains open. | Re-open MySQL migration, runtime and restore evidence if hosted MySQL becomes advertised. |

## Non-goals

- Product workflow redesign outside accepted specs.
- Silent data correction or destructive rewrite.
- Production freeze before every retained/advertised runtime profile gate passes.

## Context and Contracts

- Affected specs: 01-07, 11, 12, 16-17; matrix in `product-specs/README.md`.
- Plan 01 owns principal, identity-account, credential, session, auth migration.
  This plan consumes its approved schema. Must not redefine those tables.
- Plan 15 owns external-alias/QR schema; Plan 08 owns media/document/card/generated-
  artefact schema; Plan 10 owns audit writer/journal schema. This plan consumes them,
  adds only cross-cutting integrity revisions.
- Every model change needs route/service/frontend/schema sweep.
- Parent/satellite topology is a centre relation, not a duplicated database. Schema
  handoffs must preserve satellite `centre_id`, parent deployment ownership and
  explicit home-versus-operational placement for profile and attendance records.
- Test DB = migration-driven disposable SQLite, loaded before app import.
- MySQL claims need real migration/integration/restore proof.
- Decision 020 is accepted; Plan 15 owns identifier/external-alias finalisation.

## Ordered Packages

### Package 1: Site Scope Foundation

Contract: depends completed Plan 01 identity-schema package and accepted site
decisions. Allowed site-placement models,
migrations, mapping reports, selectors/contracts/tests. No runtime auth cutover or
principal/account/credential/session/external-alias schema. Red: scope/FK/rollback.
Handoff: role/site reconciliation, zero unexplained rows.

- Consume Plan 01 principal/account keys and verified identity reconciliation.
- Add effective site placement, no alias schema consumed or created.
- Add parent/satellite placement and inherited-scope keys without collapsing a
  satellite's centre identity into its parent.
- Preserve current role/site assignments via reviewed migration.

### Package 2: Time and Integrity

Contract: depends Package 1 stable keys. Allowed migrations/models/services/tests
for time/check/uniqueness. No product workflow redesign. Red: naive datetime,
disabled constraints, duplicate/concurrent writes. Handoff: SQLite and each
retained hosted-profile migration/runtime evidence.
Each domain table waits for owning-plan migration handoff. Changes use new owner-
approved forward integrity revision; no owner model/service workflow rewrite.

- Convert instants to timezone-aware UTC; keep centre-local business dates only where reporting requires.
- Add reliable update timestamp behaviour.
- Prove `AuditBase` defaults generate UUIDv7 primary keys and record insert/
  index evidence for high-write attendance tables, especially
  `sevadar_attendance`, before production schema freeze.
- Add status/date checks + uniqueness constraints for assignment, attendance,
  certificates, skills, languages, families, headcounts. Availability schema exclusion
  requires AV-01-12 and AV-02-12 `RETIREMENT_ACTIVE`; until then it remains outside
  final integrity work. Family
  membership specifically needs database/runtime no-overlap enforcement so one
  member has at most one active household at any instant; boundary/concurrency tests
  consume Plan 02's effective-period schema/migration handoff. Plan 12 adds only final
  guard/integrity revision, not family workflow or source migration.
- Plan 24 retirement guard, source reconciliation and cleanup must complete before
  Plan 12 freezes target schema. Plan 12 verifies no retired availability table,
  constraint or active migration path remains; it does not own retirement workflow.
- Test SQLite migrations + runtime behaviour. Add MySQL compatibility tests only if hosted MySQL stays advertised profile; PostgreSQL not retained.

### Package 3: Cross-Cutting Reference Integrity

Contract: depends Packages 1/2 plus Plans 07/08/10/15 schema handoffs. Allowed only
cross-cutting FK/check/index revisions and tests over their tables. No audit, alias,
token, file, card or generated-artefact table creation; no content migration. Red:
direct SQL tamper, cross-centre links, orphan writes. Handoff: integrity/recovery evidence.

- Add cross-module FKs/checks linking canonical audit IDs and protected domain rows.
- Verify selected attendance centre is within approved parent/satellite scope;
  preserve profile home-centre ownership across operational entries.
- Verify Plan 07 intake, Plan 15 alias/token and Plan 08 file/card/generated-artefact references.
- Replace weak generic links only through owner-plan-approved integrity migration.

### Package 4: Migration and Evidence

Contract: evidence/reconciliation only after Packages 1-3. Allowed bounded scripts,
reports, fixtures and QA. No silent correction/deletion. Red: count/hash/collision/
orphan mismatch and interrupted recovery. Handoff: signed reconciliation and
production-freeze recommendation.

- Inventory current rows, routes, raw SQL, frontend contracts before each migration.
- Reconcile counts, checksums, external IDs, QR/card links, orphaned records.
- Run fresh and upgrade migrations from empty and representative databases.
- Capture rollback, restore, independent QA evidence.

## Concrete Steps

1. Approve decisions/specs; freeze package-specific model/contract inventory.
2. Create package feature branch; capture red migration/integrity/contract tests;
   set plan `Active` for that package.
3. Implement one owner-approved forward-migration package at a time; reconcile before next.
4. Run fresh/upgrade/rollback + two-centre evidence per supported database.
5. Run independent QA; resolve findings; repeat full schema/contract sweep.

Workdirs: target `apps/backend`, `apps/frontend`, root; current source repos before
approved cutover. Each package gets separate feature branch/PR.

## Validation

- Backend guard: `uv run --env-file .env.test python -m app.cli
  verify-test-database`; expected disposable SQLite, dev URL/`db.sqlite3` rejected.
  Then `uv run --env-file .env.test alembic upgrade head`,
  `uv run --env-file .env.test pytest app/tests/test_migrations.py
  app/tests/test_schema_integrity.py -q`, full pytest, `uv run ruff check .`,
  `uv run mypy app`.
- Before package activation record `<start-revision>`, `<end-revision>`, backup path/
  hash. Rehearse `alembic downgrade <start-revision>` then
  `alembic upgrade <end-revision>` under `.env.test`; expected package counts/hashes
  restored. Non-downgradable package uses recorded `app.cli db backup/restore`
  commands, verifies same hashes before proceeding.
- Frontend/contracts: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`; generated API types clean.
- MySQL only if retained: exact Compose/profile migration, integration and restore
  commands from Decision 002 target matrix.
- Raw SQL/attribute sweep: planned `uv run python scripts/validate_schema_refs.py`;
  zero stale paths or unscoped SQL.
- Data: before/after counts, checksums, collisions, orphans, quarantines.
- Recovery: downgrade where safe; else tested backup/restore plus write reconciliation.
- Independent QA: migration + data evidence reviewed separately from implementer.

## Recovery

Each package has bounded forward migration, idempotent reconciliation, explicit rollback/restore boundary. Stop on count/hash/collision mismatch; preserve source rows, quarantine ambiguity. Never repair production data manually outside audited migration/reconciliation operation.

## Artefacts and Interfaces

Inventory, migrations, schema/API/client diffs, reconciliation reports, alias/card maps, audit/file integrity evidence, database target matrix, restore reports.

## Exit Criteria

Domain shape stays recognisable, but identity, site scope, time, integrity, audit, file, card, attendance, migration contracts explicit and tested before production schema freeze.

## Final Evidence

Approved decisions/specs, completed packages, exact commands/results, migration and reconciliation reports, QA disposition, changed files, skipped checks, residual risks, production-freeze recommendation.
