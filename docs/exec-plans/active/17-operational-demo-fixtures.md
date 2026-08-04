# Operational Demo Fixtures

Status: Approved
Owner: Lead developer
Approvers: Product, Platform, Security, Privacy, QA
Date: 2026-07-28
Authority/spec: [Spec 15](../../product-specs/15-development-fixtures-and-reference-data.md),
[Decision 002](../../decisions/002-database-and-local-deployment.md),
[Decision 004](../../decisions/004-development-fixture-data.md),
[Plan 14](14-desktop-packaging-release.md)
Scope label: reliability/security
Approval evidence: User approved Plan 17 on 2026-07-29; satellite-centre fixture coverage required for main-centre-managed satellites.
Feature branch: test/plan-17-operational-fixtures

Retirement gate: the availability fixture change below applies only after Decision
028 is Accepted and `AV-04-17` is `RETIREMENT_ACTIVE` by Plan 17 owner. Existing approved
fixture scope remains unchanged until then. As of 2026-08-04 Package 3: `AV-04-17`
is `READY` awaiting Plan 17 owner `ACCEPTED`
(`evidence/retirement/plan-24-availability-handoffs.json`). Note: Plan 24 Package 2
already set demo fixture expected `sevadar_availability` count to 0 under Plan 24
ownership; Plan 17 owner still records `ACCEPTED` / `RETIREMENT_ACTIVE` for the
handoff contract.

## Purpose

Extend the fixture foundation into a useful, safe operational demo dataset before
release. Developers and testers should get a seeded app that exercises common
screens without copying SQLite files or using production data.

## Progress

- [x] Product/QA approve minimum workflow coverage and sample labels, including
  satellite-centre sample records.
- [x] Security/Privacy approve synthetic contact rules and no-source-data checks.
- [x] Backend fixture schema, seed code and idempotence tests complete.
- [x] Generated SQLite QA artefact contains operational rows from reviewed JSON.
- [x] Fail-closed source/count validation and deterministic reseed coverage recorded
  in `evidence/testing/plan-17-fixture-validation-9874c38/`.
- [ ] Release candidate QA uses the generated operational fixture.

## QA Review

- [x] Independent QA executed against `316efd0a277c68589111aa85ea6a69a0b7a7ce35`.
- [ ] Final QA passed; review failed on release-candidate, workflow-smoke,
  satellite-scope and current-SHA evidence gates.
- Report: [`docs/role-reviews/plan-17-316efd0a277c68589111aa85ea6a69a0b7a7ce35.md`](../../role-reviews/plan-17-316efd0a277c68589111aa85ea6a69a0b7a7ce35.md).

Plan remains active. Do not move to `completed/` until findings are corrected
and QA reruns against a new immutable target.

## Evidence

- Package 1-3 evidence is recorded under
  `evidence/fixtures/plan-17-operational-fixtures-41cfb15/`. The reviewed seed
  command remains `uv run --locked python -m app.cli seed demo` after Alembic
  migration, and the QA manifest now enforces expected row counts for operational
  fixture tables.
- Additional fail-closed fixture validation evidence is recorded under
  `evidence/testing/plan-17-fixture-validation-9874c38/`.
- Handoff to Plan 18: the generated fixture manifest includes satellite-centre,
  member, family, sevadar, seva, waitlist and rotation rows from reviewed JSON.

## Non-goals

- Copying, committing or hand-editing SQLite database files.
- Importing production people, credentials, attendance, uploads or operational rows.
- Full parity-sized data volumes or load testing.
- Attendance demo rows before attendance provenance model is ready.

## Context and Contracts

- Plan 05 delivered fixture plumbing, minimal centres/RBAC/users, demo marker and
  CI artefact checks. It did not seed operational people or workflow records.
- Source of truth remains migrations plus reviewed JSON/CSV fixture inputs under
  `apps/backend/fixtures/`; generated SQLite is disposable output only.
- `apps/backend/fixtures/demo/operational.json` is the reviewed operational fixture
  source and owns expected row counts for tables it seeds.
- `python -m app.cli seed demo` must rebuild the same dataset from an empty
  migrated DB. Docker Compose may call the same seed path, but must not ship a
  copied database.
- Fixture rows use stable deterministic keys via `fixture_id`. No generated DB ID
  becomes fixture source.
- Synthetic contacts use `.invalid` email domains and reserved/test phone sinks.
  Outbound email, SMS and webhooks stay disabled.
- Production startup and seed commands keep rejecting the durable demo marker.
- Larger centres may maintain data for smaller satellite centres in the main centre's
  SIMS database rather than running a separate SIMS instance. Demo fixtures must
  include this shape: Hobart and Launceston under Melbourne, and Darwin under Sydney,
  with satellite sangat, phone-tree, sevadar and regular satsang attendance coverage
  only where the relevant schema/provenance gates are ready. Parent-scoped fixture
  users must inherit satellite visibility, while satellite-only users remain scoped.

## Ordered Packages

### Package 1: Fixture Shape and Review

Define reviewed fixture files and expected row counts. Minimum release dataset:

- 6-10 members split across MEL/SYD plus satellite samples for HBA/LST under MEL and
  DRW under SYD. Satellite records remain maintained in the parent centre database,
  not separate generated databases.
- 2 families with linked members.
- 3-4 sevadars with centre and role/status coverage. After Decision 028 acceptance
  and AV-04-17 `RETIREMENT_ACTIVE`, no availability fixture rows.
- At least 1 satellite sevadar and 1 satellite family/phone-tree sample where the
  current schema supports it.
- Active seva assignments covering at least two seva areas.
- 2-3 waitlist entries, including assigned caller and contact-attempt history if
  the current schema supports it.
- 1 rotation cycle with proposal rows that exercise KEEP/ROTATE/NEW paths.
- Optional regular satsang attendance rows for main and satellite centres only after
  attendance provenance gates are ready; selected-centre entry must preserve the
  satellite `centre_id` in the parent database.

Red tests first: missing fixture file, duplicate stable key, non-`.invalid` email,
non-reserved phone, FK orphan, wrong count, production marker missing.

### Package 2: Seeder Implementation

Extend `apps/backend/app/fixtures.py` and `apps/backend/fixtures/demo/` with
idempotent upserts in dependency order. Keep one command:
`uv run --locked python -m app.cli seed demo`. Red tests first: empty migrated DB
seeds all rows, repeated seed keeps same IDs/counts, production rejects seed,
existing fixture updates are deterministic.

### Package 3: QA Artefact and Release Gate

Update fixture manifest/build verification so generated `sims-qa-sqlite-<sha>`
contains the operational rows and no WAL/SHM/uploads/source data. Plan 14 release
candidate package must depend on this plan before signed RC QA starts.

### Package 4: Demo Smoke Coverage

Add backend/API or browser smoke paths that prove seeded users can view realistic
members, sevadars, waitlist and rotation screens under their role/centre scope.
Keep auth, centre isolation and production-demo rejection checks active.

## Validation

- Backend fixture tests fail before implementation and pass after:
  `uv run --locked --env-file .env.test pytest app/tests/test_fixtures.py -q`.
- Fresh DB build:
  `DB_URL=sqlite:///<tmp>/sims-qa.db APP_ENV=development uv run --locked alembic upgrade head`,
  then `DB_URL=sqlite:///<tmp>/sims-qa.db APP_ENV=development uv run --locked python -m app.cli seed demo`;
  expected counts match the fixture manifest and repeat unchanged.
- Full backend gates: `uv run --locked ruff check .`,
  `uv run --locked ruff format --check .`, `uv run --locked mypy app`,
  `uv run --locked --env-file .env.test pytest`.
- Frontend gates and smoke evidence for seeded operational screens before RC:
  `npm run format`, `npm run lint`, `npm run typecheck`, `npm test`,
  `npm run build`.
- Archive verifier confirms generated SQLite artefact has only reviewed fixture
  data, expected counts, no uploads and no WAL/SHM residue.

## Recovery

Delete generated fixture DB and rebuild from migrations plus fixture inputs. On
PII/contact leak or source-data suspicion: stop publication, remove available
artefacts, preserve logs, notify Security/Privacy, rotate affected credentials and
publish a new unique fixture artefact only after review. Never patch a generated
SQLite file in place.

## Artefacts and Interfaces

Fixture JSON/CSV files, seed manifest/counts including satellite coverage, generated
SQLite QA artefact, verification output, demo login notes, QA smoke report, release
handoff to Plan 14.

## Final Evidence

Exact seed commands/results, row counts, fixture-file digests, archive verifier
output, UI/API smoke evidence, privacy review, skipped optional attendance rows
and Plan 14 release-gate acknowledgement.
