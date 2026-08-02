# Seva Demand and Allocation Report

Status: Approved
Owner: Lead developer
Approvers: Product, Seva Operations, Security, QA
Date: 2026-08-02
Authority/spec: [Spec 06](../../product-specs/06-events-seva-taxonomy-assignments.md),
[Spec 10](../../product-specs/10-reports-exports.md),
[Decision 025](../../decisions/025-team-wise-seva-allocation.md),
[Decision 029](../../decisions/029-seva-demand-and-allocation-report.md),
[Decision 003](../../decisions/003-v1-parity-and-v2-enhancements.md),
[Decision 012](../../decisions/012-centre-topology-and-gated-check-in.md),
[Decision 013](../../decisions/013-utc-time-and-server-pdf-provenance.md),
[Decision 017](../../decisions/017-site-scope-placement-and-external-ids.md),
[Decision 018](../../decisions/018-audit-writer-and-database-enforcement.md),
[Decision 019](../../decisions/019-schema-foundation-before-production.md); PAR-020
in [parity register](../../parity/v1-v2-register.md)
Scope label: parity
Approval evidence: Other developer approval in source requirement branch `840296f` covers
the demand/report slice; user confirmed that approval is authoritative on 2026-08-02.
Decision 025 remains a separate Review-gated canonical staffing authority.

## Purpose

Deliver a bounded PAR-020 demand/report slice using a frozen read-only contract for
Decision 025 effective-dated requirements, dated distinct assignment occupancy,
explicit `Unconfigured demand` rows and a centre-scoped read-only allocation report
with bounded CSV export. This
does not close PAR-020's team board, vacancy workflow or owned follow-up gaps. No
Supply entity. No Tour EOI path.

## Progress

- [x] Decision 029 accepted for adapter/report scope.
- [ ] Decision 025 accepted for canonical staffing changes.
- [x] Spec 06/10 demand/report slice approved by authoritative requirement owner.
- [ ] Plans 01, 02, 08, 10 and 12 handoffs and red baselines captured.
- [ ] Packages 1-3 done with migration/browser evidence.
- [ ] Independent QA, rerun and owner handoff done.
- [ ] PAR-020 register updated with slice evidence; PAR-020 remains open until the
  Decision 025 team board and vacancy outcome are complete.

Plan 25 is approved for adapter/report work. Canonical staffing-write changes remain
blocked until Decision 025 is accepted.

## Discoveries

- Backend has `Seva` with `ACTIVE`/`INACTIVE`/`CLOSED` and deletion state, but no
  `seva_demand` table, routes or permissions.
- Current assignment data and dates must support the Decision 025 dated occupancy
  selector before counts can be authoritative.
- Frontend `/reports` is a placeholder; Plan 08 owns generic report provenance.
- Plan 13 owns Tour EOI/capacity allocation. Plan 02 owns shared migration execution.
- Legacy `scripts/migrate_legacy.py` defers demand/allocation.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-08-02 | Separate demand/report authority from Tour and generic reports. | PAR-020 demand is not Tour publication; provenance is shared. | Plan 25 owns exact demand/report slice. |
| 2026-08-02 | Use effective-dated Decision 025 requirements keyed by Event/team/role. | Demand must not become a second authority. | Report selects one applicable period by date. |
| 2026-08-02 | Count dated distinct assignment occupancy. | Current `ACTIVE` alone hides future and ended assignment state. | Report requires `as_of_date` and dated occupancy tests. |

## Non-goals

- Tour EOI, eligibility, versioned publish, Prashad or `tour_*` allocation.
- Rotation proposals, waitlist allocation signals or final rotation XLSX.
- Inventory, procurement, recipes, dietary tracking or generic report catalogue.
- Canonical audit writer or generic artefact implementation; Plan 10/08 contracts are
  prerequisites and must not be replaced by an interim writer.
- V1 family-address display fixes.

## Context and Contracts

- Decision 029 and the Spec 06/10 demand/report slice are approved for this plan.
  Decision 025 remains `Review`; canonical staffing-requirement writes remain blocked
  until Decision 025 acceptance.
- Consume Plan 01 authenticated principal/site context and Plan 12 site/integrity
  handoffs. Parent/satellite inheritance and satellite isolation apply to every query.
- Consume Plan 10 canonical audit writer for demand mutations and material exports.
  If unavailable, the package remains blocked; no `record_audit` substitute is allowed.
- Consume Plan 08 generic report provenance for UTC generation, checksum, frozen scope,
  formula neutralisation and retention fields.
- Plan 25 owns exact `/api/v1/seva-demand` adapter and `/api/v1/reports/allocation`
  child paths plus the allocation report read model. Canonical requirement writes and
  assignment status/revision/quarantine remain with Plan 02/Spec 06. Plan 02/Spec 06
  hand off canonical requirement ID/revision schema, writer, transaction and CAS
  contract before canonical staffing-write exposure. Plan 02's team-wise allocation
  package remains Decision 025-gated; its assignment status/revision/quarantine handoff
  is required only for Package 2. Plan 08 owns generic reports and artefact
  infrastructure.
- Until Decision 025 is accepted, Package 1 may implement only the frozen read-only
  requirement contract and boundary fixtures; it must not persist or alter canonical
  staffing requirements.
- Plan 02 owns the shared migration runner. Plan 25 owns mapping rules and evidence,
  then hands an idempotent mapping manifest to Plan 02.
- Occupancy counts distinct non-deleted, non-quarantined, non-superseded assignments
  with valid `ACTIVE`/open-ended or `CLOSED`/dated status pairs, non-null start date
  on/before `as_of_date`, and end date null/on-or-after the date. Unconfigured
  occupancy is visible, not a vacancy.
- Required count is positive; revisions are current and non-superseded; Event, centre,
  leaf area, role and shared ancestor-aware `MASTR`/`ATTE` predicate are checked at API
  and service boundaries. Event writes require active/effective Event; historical reads
  may select inactive Events only with explicit scope and `as_of_date`.

## Ordered Packages

### Package 1: Permissions and Demand Adapter

Prerequisite: accepted Decision 029, accepted Spec 06/10 slice, Plan 01 and Plan 12
handoffs, and Plan 10 writer interface. Decision 025 acceptance is required before
canonical staffing-write exposure. Plan 02 assignment/migration handoff is required
for Package 2 occupancy reads, not Package 1 adapter work.
The adapter has no independent demand writer and Plan 01 supplies central role grants.
Allowed paths: named demand adapter/service/route, generated contracts and tests. No-touch:
Tour, rotation/waitlist, Plan 08 artefact schema and Plan 10 audit tables. First red:
`uv run --env-file .env.test pytest app/tests/test_seva_demand.py -q` proves missing
adapter contract, positive effective requirement mapping, zero/negative rejection,
Event/team/role scope and replacement behaviour. Handoff: Plan 01 permission grant,
API contract and scoped adapter evidence.

### Package 2: Allocation Report Read Model

Prerequisite: Package 1, Plan 02 assignment status/revision/quarantine handoff (not its
Decision 025-gated team-wise allocation package), Spec 06 ownership and Plan 10/08
handoffs. Allowed paths: allocation report service/route and
tests. Report stays read-only. First red:
`uv run --env-file .env.test pytest app/tests/test_allocation_report.py -q` proves
dated Met/Over/Short rows, distinct occupancy, malformed status/date exclusion,
`MASTR`/`ATTE` exclusion, owned allocation issues, `Unconfigured demand`,
filter-before-totals, separate configured/unconfigured totals and two-centre denial.
Handoff: read-model contract, golden fixtures and filter evidence.

### Package 3: CSV Export, Frontend and Legacy Mapping

Prerequisite: Package 2, Plan 08 provenance and Plan 10 audit handoffs. Plan 25 owns
read-only demand mapping analysis and evidence; Plan 02 owns importer execution after
Decision 025 acceptance. Allowed paths: allocation export child route, frontend
allocation report surfaces, read-only mapping manifest, fixtures and tests. First red:
`uv run --env-file .env.test pytest app/tests/test_allocation_report_export.py -q`
proves export permission, formula neutralisation, checksum/filter freeze, TOTAL
consistency, denial without artefact and audit correlation. Browser evidence proves
read-only demand contract and report read remain separate; demand writes stay deferred
until Decision 025 acceptance.

## Concrete Steps

1. Record Decision 029 approval for the adapter/report slice and retain Decision 025 as
   the canonical staffing-write gate; update authority links and gates.
2. Set Plan 25 `Approved`, then create a feature branch and capture each package's
   first-red command before implementation.
3. Implement Package 1 and prove centre isolation before report work.
4. Implement Package 2 with dated occupancy and `Unconfigured demand` golden cases.
5. Implement Package 3 export provenance, frontend and read-only mapping evidence;
   defer Plan 02 importer handoff until Decision 025 acceptance.
6. Capture independent QA on one immutable SHA and update PAR-020 only with evidence.

## Validation

- Test DB guard uses disposable `.env.test` SQLite and rejects development databases.
- Backend package tests, full pytest, migration upgrade, Ruff and mypy pass.
- Frontend lint, typecheck, tests and build pass; generated contracts are current.
- Runtime/browser tests cover two-centre scope, dated occupancy, unconfigured demand,
  CSV totals and export denial.
- Security tests prove writer omission, transaction rollback, no PII in report audit
  evidence and formula-neutralised CSV.
- Malformed assignment status/date tests prove owned issue ID, owner, review date and
  audit evidence are recorded without affecting occupancy.
- Independent QA binds migration head, fixture/export digests and target SHA.

## Recovery

Stop at package boundary. Before migration, capture encrypted backup path/hash and
restore rehearsal on a disposable clone. On count, unique or scope mismatch, freeze
writes, restore and rerun prior-revision smoke. Do not invent occupancy history.
Failed export leaves no authoritative artefact; denied export is audited. Soft-deleted
demand remains recoverable only through an explicit approved restore path.

## Final Evidence

Accepted decisions and specs, exact paths/commands/results, migration mapping counts,
centre-isolation tests, dated variance golden cases, unconfigured-demand evidence,
export checksum/digests, browser proof, QA disposition, skipped checks and residual
risk. Before `Approved`, all headings, ownership boundaries, gates and recovery steps
must be reviewable. No code starts from this Draft.
