# Seva Demand and Allocation Report

Status: Active
Owner: Lead developer
Approvers: Product, Seva Operations, Security, QA
Date: 2026-07-31
Authority/spec: [Spec 06](../../product-specs/06-events-seva-taxonomy-assignments.md),
[Spec 10](../../product-specs/10-reports-exports.md),
[Decision 003](../../decisions/003-v1-parity-and-v2-enhancements.md),
[Decision 012](../../decisions/012-centre-topology-and-gated-check-in.md),
[Decision 013](../../decisions/013-utc-time-and-server-pdf-provenance.md),
[Decision 017](../../decisions/017-site-scope-placement-and-external-ids.md),
[Decision 018](../../decisions/018-audit-writer-and-database-enforcement.md),
[Decision 019](../../decisions/019-schema-foundation-before-production.md),
[Decision 029](../../decisions/029-seva-demand-and-allocation-report.md);
PAR-020 in [parity register](../../parity/v1-v2-register.md)
Scope label: parity
Approval evidence: User approved Plan 25 (formerly drafted as Plan 25) to proceed on 2026-08-01. User set Status
Active on 2026-08-03 after Specs 06/10 Decision 029 slices approved and Package 1
handoffs confirmed; Package 1 first-red baseline recorded below.
Feature branch: feature/plan24-seva-demand-allocation (Plan 25)

## Purpose

Close PAR-020: persist planned seva headcount per event and leaf seva area, compare
it live to distinct active non-deleted `seva` assignments, and ship a centre-scoped
read-only allocation report with CSV export. No Supply entity. No Tour EOI path.

## Progress

- [x] Decision 029 Accepted; Specs 06/10 allocation/demand slice approved.
- [x] Plans 01/10/08 Package 3 / 12 Package 1 handoffs + red baselines captured.
- [ ] Packages 1-3 done with migration/browser evidence.
- [ ] Independent QA, rerun, handoff done.
- [ ] PAR-020 register updated Keep → Implemented with evidence.

Update each checkpoint. Unchecked till evidence exist.

## Discoveries

- Backend has `Seva` (`ACTIVE`/`INACTIVE`/`CLOSED`, `deleted_at`) and
  Attendance Register exclusion helpers; no `seva_demand` table, routes or
  permissions.
- Frontend `/reports` is the reports hub; **Allocation** sidebar lands on
  `/allocation` (`seva_demand.*`); **Allocation report** is `/reports/allocation`
  (`reports.allocation.*`). Admin **Reports** lands on the hub.
- Plan 13 owns Tour EOI/capacity allocation (Decision 024). Plan 08 owns generic
  report provenance/export pipeline. This plan owns demand schema and the
  allocation-gap report only.
- Legacy `scripts/migrate_legacy.py` explicitly defers demand/allocation.
- 2026-08-03: User confirmed Package 1 handoffs OK (Plans 01 + 12 Package 1;
  Plan 10 writer or interim `record_audit` fail-closed). Plan 08 Package 3
  provenance deferred until Package 3.
- 2026-08-03 Package 1 first-red baseline: command
  `uv run --env-file .env.test pytest app/tests/test_seva_demand.py -q` —
  `app/tests/test_seva_demand.py` absent; `app/models/seva_demand.py` absent.
  Expected red before Package 1 (collection/file-not-found). Agent host had no
  `uv` on PATH; re-run locally to attach exact pytest stderr if desired.
- 2026-08-03 Package 1 implemented: `seva_demand` model + Alembic `0046_seva_demand`,
  permissions `seva_demand.read/write` and `reports.allocation.read/export` seeded,
  service/routes under `/api/v1/seva-demand`, interim `audit_service.record_audit`
  (Plan 10 journal not required for Package 1). Green:
  `uv run --env-file .env.test pytest app/tests/test_seva_demand.py -q` → 9 passed.
  OpenAPI contracts regenerated.
- 2026-08-03 Package 2 first-red: `test_allocation_report.py` absent (collection
  failure) before implementation.
- 2026-08-03 Package 2 implemented: `allocation_report` service +
  `GET /api/v1/reports/allocation` (read-only; write methods 405). Centre scope via
  event; Met/Over/Short + filter-before-summary; distinct ACTIVE non-deleted
  `sevadar_id`. Green:
  `uv run --env-file .env.test pytest app/tests/test_allocation_report.py -q` →
  7 passed. OpenAPI contracts regenerated.
- 2026-08-03 Package 3 first-red: `test_allocation_report_export.py` absent
  (collection failure) before implementation. Plan 08 `reporting.py` provenance
  helper still absent — Package 3 implements Decision 013-aligned provenance
  locally on the allocation export.
- 2026-08-03 Package 3 implemented: `allocation_report_export` +
  `GET /api/v1/reports/allocation/export` (`reports.allocation.export`; denial
  audited with no artefact); formula-neutralised CSV; SHA-256 over streamed
  bytes; frozen filter scope; TRANSIENT stream TTL headers. Frontend
  `/reports/allocation` for the allocation report; `/reports` hub lists
  **Allocation report**. Export hidden without export perm. Legacy
  `migrate_legacy.py` maps SevaDemand → `seva_demand` via event/leaf aliases
  (counts/collisions/skips; never invents allocated). Green:
  `uv run --env-file .env.test pytest app/tests/test_allocation_report_export.py -q`
  → 6 passed. OpenAPI contracts regenerated.
- 2026-08-03 Decision 030 Accepted: creating a depth-1 area auto-creates a
  same-named depth-2 assignable leaf; Alembic `0047_default_seva_area_leaves`
  backfills terminal areas and remaps FKs; demo fixtures remapped to leaves.
- 2026-08-03 UI split (v1 parity): demand planning at `/allocation` with inline
  edit (PATCH) + soft-delete; allocation-gap report at `/reports/allocation`
  with footer TOTAL (required/allocated/variance/status) matching v1 Summary
  under the result list; Specs 06/10 and Decision 029 wording updated and
  approved for this slice.
- 2026-08-03 Taxonomy columns (v1 parity): demand list, report table and CSV
  show Category, Area and Sub-area separately (API `category_name` /
  `area_name` / leaf `seva_area_name`); picker/filter label is Sub-area, not
  “Leaf area”. Decision 029/030 and Specs 06/10 updated; Progress Packages 1–3
  evidence / PAR-020 Implemented remain open until browser + QA pack.
- 2026-08-05 current-main review: inactive event writes, export failure auditing,
  legacy demand count/target validation and taxonomy code bounds were hardened.
  Migration, browser, independent-QA and PAR-020 evidence remain open until a
  new immutable target SHA is rerun.

## Decision Log


| Date       | Decision                                                                                | Reason                                                                    | Consequence                                                                          |
| ---------- | --------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| 2026-07-31 | Separate Plan 25 from Plan 08/13.                                                       | PAR-020 demand≠Tour publish; report provenance shared, domain owned here. | Plan 08 keeps generic artefacts; Plan 13 untouched.                                  |
| 2026-07-31 | Soft-delete demand with `deleted_at`; unique among active rows.                         | Match `seva` soft-delete; allow replacement after delete.                 | Report excludes soft-deleted demand.                                                 |
| 2026-07-31 | Freeze permission codes `seva_demand.read`/`write`, `reports.allocation.read`/`export`. | Decision 029 freezes catalogue names.                                     | Seed + matrix must use these codes.                                                  |
| 2026-08-03 | Proceed Package 1 with confirmed handoffs.                                              | Specs 06/10 Decision 029 slices approved; v1 parity path.                 | Plan may move Active after Package 1 first-red capture; Plan 08 waits for Package 3. |
| 2026-08-03 | Expose Category / Area / Sub-area columns on demand, report and CSV.                    | v1 Seva Demand + Allocation Report list/CSV show all three.               | API adds ancestry names; write key stays leaf `seva_area_id`.                        |


## Non-goals

- Tour EOI, eligibility, versioned publish, Prashad, `tour_requirement` /
`tour_allocation` (Plan 13 / Decision 024).
- Rotation proposals, waitlist “already allocated”, final rotation XLSX.
- Inventory, procurement, recipes, dietary tracking.
- Generic report catalogue beyond allocation/demand (Plan 08 Package 3).
- Canonical audit writer/journal implementation (Plan 10); this plan only
consumes the writer interface for demand mutations and material exports.
- V1 Sangat family-address display fix bundled on `allocation-report`.

## Context and Contracts

- Authority is Decision 029. Draft plan authorises **no** implementation until
Decision 029 is Accepted and this plan is Approved → Active.
- Consume Plan 01 authenticated principal/site context and Plan 12 Package 1
centre/placement scope. Parent+satellite inheritance and satellite-only
isolation apply to every demand and report selector.
- Consume Plan 10 canonical audit writer for demand create/update/soft-delete and
successful/denied material exports. Same transaction as owning mutation or
generation record. Do not redefine audit schema.
- Consume Plan 08 Package 3 report provenance patterns (UTC `generated_at`,
checksum, frozen filter scope, formula neutralisation, retention class) for CSV
artefacts. Plan 25 owns allocation report routes/services and demand domain.
- Demand ownership: seva/planning. Report read models/exports: reports module.
- Allocated supply = count distinct `sevadar_id` on `seva` where `event_id` and
`seva_area_id` match, `status=ACTIVE`, `deleted_at IS NULL`. Never store
allocated on `seva_demand`. Never count `INACTIVE`/`CLOSED`/soft-deleted.
- Variance = `allocated − required_count`. Status: `Met` / `Over (+n)` /
`Short (n)`. Same rules for filtered summary and CSV TOTAL.
- Exclude Attendance Register / legacy `ATTE` via existing
`EXCLUDED_AREA_NAMES` (and code-family equivalents). No parallel catalogue.
- Event-type cascade: event and leaf seva area must share compatible event type.
- `required_count` ≥ 0 (zero allowed); notes bounded ≤ 255 chars.
- Export permission never follows from report read alone.

## Ordered Packages

### Package 1: Schema, Permissions and Demand CRUD

Prerequisite: Decision 029 Accepted; Plans 01 and 12 Package 1 site context;
Plan 10 writer interface available or interim `record_audit` path documented with
fail-closed gap until Package 1 of Plan 10 lands. Allowed new paths:
`apps/backend/app/models/seva_demand.py`,
`app/services/seva_demand.py`, `app/api/routes/seva_demand.py`, Alembic revision
creating `seva_demand`, `app/models/role_enum.py` permission + matrix seed,
matching OpenAPI/client types, `app/tests/test_seva_demand.py`. Touch
`app/api/main.py` router mount and models `__init__` only as required. No-touch:
Tour tables, rotation/waitlist, Plan 08 media/card schema, Plan 10 audit journal
tables. First red:
`uv run --env-file .env.test pytest app/tests/test_seva_demand.py -q` fails
unique `(event_id, seva_area_id)`, zero vs negative count, Attendance Register
reject, event-type mismatch, two-centre isolation, soft-delete exclusion and
replacement unique key. Handoff: migration revision, permission seed, API/client
contract, centre-scoped CRUD evidence.

### Package 2: Allocation Report Read Model

Prerequisite: Package 1. Allowed new/owned paths:
`app/services/allocation_report.py`, `app/api/routes/reports_allocation.py` (or
reports router slice owned by this plan), tests
`app/tests/test_allocation_report.py`. Reuse `seva` and `seva_area` read-only.
No-touch: demand write routes (report stays read-only), Tour/rotation exports.
First red:
`uv run --env-file .env.test pytest app/tests/test_allocation_report.py -q`
fails Met/Over/Short golden rows, distinct-sevadar counting, inactive/soft-deleted
exclusion, filter-before-totals, write-method reject, cross-centre denial,
parent/satellite inheritance. Handoff: read-model contract, golden fixtures,
filter/summary evidence.

### Package 3: CSV Export, Frontend and Legacy Mapping

Prerequisite: Package 2; Plan 08 Package 3 provenance contract consumed or
equivalent provenance fields implemented here with Decision 013 alignment; Plan
10 export audit events. Allowed:
`app/services/allocation_report_export.py` (or reporting helper owned here),
export route under reports, frontend
`apps/frontend/src/app/(app)/reports/allocation/` report surface and
`apps/frontend/src/app/(app)/allocation/` demand surface, hub link from
`apps/frontend/src/app/(app)/reports/`,
`scripts/migrate_legacy.py` demand mapping slice (or dedicated importer owned
here), fixtures, browser evidence,
`app/tests/test_allocation_report_export.py`. No-touch: Plan 13 Tour workbook,
rotation final sheet. First red:
`uv run --env-file .env.test pytest app/tests/test_allocation_report_export.py -q`
fails missing `reports.allocation.export`, formula injection, checksum/filter
freeze, TOTAL consistency, denial-without-artefact, audit correlation. Browser:
`/reports/allocation` ships the report (footer TOTAL; Category/Area/Sub-area
columns); `/allocation` ships demand CRUD (create/edit/soft-delete; same
taxonomy columns); `/reports` is the hub; export hidden without
permission. Legacy: map `SevaDemand` → `seva_demand` via event and leaf area
aliases; preserve `required_count`/notes; never invent allocated history. Handoff:
export digests, browser evidence, migration counts/collisions, PAR-020 evidence
pack.

## Concrete Steps

1. Accept Decision 029; approve Specs 06/10 allocation slice and this plan;
  freeze permission codes in Decision Log.
2. Create feature branch; capture each package first-red command; set plan
  `Active` only with approval evidence.
3. Package 1 schema/permissions/CRUD; prove centre isolation before report work.
4. Package 2 read model and golden Met/Over/Short fixtures.
5. Package 3 export provenance, frontend, legacy mapping; independent QA on one
  immutable SHA; update PAR-020 register.

## Validation

- Test DB guard: `uv run --env-file .env.test python -m app.cli verify-test-database`;
expect disposable SQLite path, never development `db.sqlite3`.
- Backend focused: package pytest commands above; expect zero failures and
documented expected reds only before green.
- Backend broader: `uv run --env-file .env.test alembic upgrade head`,
`uv run --env-file .env.test pytest`, `uv run ruff check .`, `uv run mypy app`.
- Frontend: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`,
`npm run build`; generated API types clean.
- Runtime/browser: two-centre fixtures; demand create with event-type cascade;
report filters + summary; CSV open with TOTAL; export denied without
`reports.allocation.export`; soft-deleted seva absent from allocated.
- Security: omitted-writer / rollback with demand mutation; no PII dump in export
audit evidence; formula-neutralised CSV.
- Independent QA: `docs/role-reviews/plan-25-<sha>.md` binds target SHA, migration
head, fixture/export digests; full required rerun before PASS.

## Recovery

Stop at package boundary. Before target migration: encrypted backup path/hash;
restore-rehearse on disposable clone; record start/end revisions. On unique-key,
count or centre-scope mismatch: freeze target writes, restore backup, run prior
revision smoke. Never invent allocated history on re-import. Failed export leaves
no partial authoritative artefact; denial still audited. Soft-deleted demand stays
recoverable via explicit restore path if added later; default report excludes it.
Feature flag or route unmount rolls back UI without dropping migrated demand rows.

## Artefacts and Interfaces

- `seva_demand` migration + unique active `(event_id, seva_area_id)`.
- Permissions: `seva_demand.read`, `seva_demand.write`, `reports.allocation.read`,
`reports.allocation.export` + role matrix.
- Demand CRUD OpenAPI/client; allocation report read model; CSV export with
checksum and frozen filter snapshot.
- Frontend demand entry at `/allocation`; allocation report at
  `/reports/allocation` (Category/Area/Sub-area columns + footer TOTAL);
  `/reports` hub catalogues Spec 10 reports.
- Legacy demand mapping report (counts, collisions, unresolved leaf areas).
- Golden Met/Over/Short fixtures; QA report; PAR-020 register update.

## Final Evidence

Accepted Decision 029, approved plan, exact paths/commands/results, migration
counts, centre-isolation and variance golden results, export digests, browser
evidence, QA disposition, skipped checks, residual risk (leaf-area mapping
ambiguity, interim audit writer if Plan 10 incomplete).

Before `Approved`: all headings present, Decision 029 Accepted, Specs 06/10 slice
approved, package file ownership does not overlap Plans 08/10/13, red/green
commands include expected results, validation/recovery executable, named approval
evidence linked. This draft authorises **no** implementation.
