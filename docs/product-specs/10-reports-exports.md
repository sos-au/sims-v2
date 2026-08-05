# Reports, Dashboards and Exports

Status: Approved
Owner: Lead developer
Approvers: Product, Seva Operations, Security, QA
Primary scope label: parity/enhancement
Target phase: v1 parity
Approval evidence: User approved Spec 10 to proceed on 2026-07-31. User approved
Decision 029 allocation-gap slice (Authority, Scope, Contracts, UX) on 2026-08-03
for v1 parity / Plan 25; user approved report-only `/reports/allocation` with
Category/Area/Sub-area columns, footer TOTAL and hub label **Allocation report**
on 2026-08-03. Decision 025 team-wise reports remain out of this approval.
Acceptance checkboxes stay unchecked until implementation evidence.
Retirement dependency: Decision 028 removes availability report fields only after
AV-04-04 `RETIREMENT_ACTIVE`; current approved report contract remains unchanged
until that handoff.
Authority: `decisions/003-v1-parity-and-v2-enhancements.md`,
`decisions/013-utc-time-and-server-pdf-provenance.md`,
`decisions/017-site-scope-placement-and-external-ids.md`,
`decisions/018-audit-writer-and-database-enforcement.md`,
`decisions/021-id-card-batch-and-distribution-lifecycle.md`,
`decisions/028-retire-availability.md`,
`decisions/029-seva-demand-and-allocation-report.md`

## Outcome

Operators can answer every v1 operational question required for legacy retirement
and export exactly the authorised data they need without relying on raw SQL,
hard-coded dashboard fixtures or unbounded memory loads. Enhancements continue after
parity. Under Decision 029, operators read a centre-scoped seva demand versus
allocated variance report and authorised CSV without mutating demand or assignments.

## Authority

- v1 parity requires the operational report/export catalogue before legacy
  retirement; Decision 013/018 govern provenance and audit for generated outputs.
- Decision 029 (Accepted) governs the allocation-gap report: Spec 06 owns
  `seva_demand` writes; this spec owns read model and CSV export. Plan 25 packages
  2-3 deliver that slice; Plan 08 Package 3 supplies generic provenance patterns;
  Plan 13 Tour reports stay separate.
- Decision 025 team-wise vacancy/board reports are out of this Decision 029 slice
  until Product promotes them; do not treat Met/Over/Short as the team board.
- Decision 028 (Accepted) retires availability report fields only after
  `RETIREMENT_ACTIVE`; it does not change the Decision 029 allocation-gap contract.

## Implementation Status

- Implemented today: limited attendance/Sangat exports and partial dashboard
  reads; Decision 029 allocation-gap report at frontend `/reports/allocation`
  (API `/api/v1/reports/allocation` + CSV export with footer TOTAL). Induction and
  WWCC/certificate compliance report at `/reports/compliance` (API
  `/api/v1/reports/compliance` + `/summary` + CSV export). Demand planning lives
  at `/allocation` (Spec 06). Sidebar **Reports** lands on the `/reports` hub
  (catalogue includes **Allocation report** and **Induction & WWCC compliance**).
  Dashboard WWCC/induction attention uses live compliance summary (not static).
- Specified but not implemented: complete v1 report/export catalogue beyond
  allocation/compliance, server-generated PDF records and criteria-driven alerts.
- Remaining dashboard fixtures: live-event / allocation cards may still be static
  design placeholders unrelated to certificate expiry.

## Scope

- Attendance register and trends.
- Complete v1 report/export catalogue before retirement, with golden fixtures for
  each required output.
- Seva/assignment report with dynamic certificate columns.
- Today's count and event/area summaries.
- Decision 029 allocation-gap report and CSV: required vs allocated vs variance
  over active `seva_demand` rows (Spec 06 source).
- Induction completion and certificate/WWCC expiry compliance report and CSV:
  centre-scoped induction status plus certificate rows matched by stable
  `certificate_type.code` (default `WWCC`), with configurable lead days and
  dashboard summary counts.
- Member/sevadar/waitlist filtered CSV/XLSX exports.
- Profile and ID-card print artefacts.
- Server-generated PDF profile sheets and ID cards from versioned templates, with
  policy-classified persistence and retention.
- Report metadata for document completeness, age-based rules, certificate status
  and centre/satellite roll-up.
- Attendance provenance reports for capture method, retrospective entry, operator
  concentration and unresolved legacy classification.
- Attendance intake/reconciliation reports for unresolved rows, candidate
  confidence, temporary subjects, accepted fuzzy matches and reversals.
- Tour EOI reports for frozen snapshot status, attendance eligibility, capacity
  gaps, requirement fulfilment, allocation versions and manual overrides.
- Dashboard cards backed only by authoritative API data.
- Saved report definitions only after base reports are stable.
- Out of Decision 029 slice: demand CRUD (Spec 06), Supply/inventory, Tour publish
  paths, rotation final sheets, XLSX beyond CSV for this report.

## Invariants

- Report selectors apply centre and field permissions before count/export.
- Parent-centre operational scope includes active satellites by default where
  topology policy permits; every report records selected/effective centre IDs and
  excludes unrelated centres.
- Export scope is frozen and recorded at generation time.
- Every authoritative export stores a bounded row/field snapshot or equivalent
  revision/hash; live-stream exports are labelled explicitly as non-authoritative.
- Every successful generated output records policy classification, actor, timezone-aware UTC
  `generated_at`, immutable effective centre/timezone/locale context ID/version/hash,
  effective data snapshot, logical generation ID and SHA-256 checksum over exact
  rendered bytes; templated outputs also retain template version. Record-bearing and
  persisted transient outputs retain retention class/policy version and the approved
  retention policy with timezone-aware UTC `retention_ttl` and
  `retention_expires_at`; outputs without an approved TTL are rejected. Stream-mode
  outputs with approved `stream_ttl` carry bounded timezone-aware UTC
  `stream_expires_at` and have no stored file artefact. Artefact ID, revision and
  retention expiry are persisted-output fields only.
- Failed generation records the logical generation ID, failure evidence and null
  output checksum/file fields; partial bytes follow quarantine cleanup rather than
  becoming an output.
- Transient reports/exports use bounded expiry or streaming and never become
  indefinitely retained solely because no policy was configured.
- CSV formula injection is neutralised.
- Output rows, columns, bytes and generation time are bounded.
- Missing/denied data is not inferred from frontend state.
- Report definitions cannot escape the caller's permissions.

## Contracts

### Allocation-gap report (Decision 029)

- Read model over non-deleted `seva_demand` rows from Spec 06: `required_count`,
  allocated (distinct `ACTIVE` non-deleted `sevadar_id` for same event + leaf area),
  variance (`allocated − required_count`), status `Met` / `Over (+n)` / `Short (n)`.
- Each row exposes Category, Area and Sub-area as separate fields (plus
  `category_name` / `area_name` / leaf `seva_area_name` on the API and CSV) —
  v1 Allocation Report list/CSV parity. Demand key remains the leaf.
- Soft-deleted demand excluded. `INACTIVE`/`CLOSED`/soft-deleted `seva` never count.
  Role does not multiply headcount. Allocated is never stored on demand.
- Filters (event, category, area, sub-area) apply before row list, summary totals and
  CSV TOTAL. Same Met/Over/Short rules for row, summary and TOTAL.
- Live read against current `seva` unless an export freezes an explicit snapshot hash
  at generation time (Decision 013 invariants above).
- Report routes are read-only: reject writes; never mutate `seva_demand` or `seva`.
- Permissions: `reports.allocation.read` for the report; `reports.allocation.export`
  for CSV. Export permission never follows from report read alone.
- CSV: filter context, rows, TOTAL; formula-neutralised; bounded; frozen filter scope,
  checksum and generation audit per Decisions 013 and 018. Successful and denied
  material exports use the canonical audit writer in the same transaction as the
  generation record. Denied export leaves denial evidence and no partial artefact.
- Centre scope follows the event under Decisions 012 and 017; parent/satellite and
  two-centre isolation match Spec 06 demand selectors.
- Rebuild as an API read model; do not migrate the Django proxy. Tour EOI reports
  remain under Decision 024 / Spec 21.

## UX

- Explicit filter summary and result count.
- Loading, empty, error, retry and export-progress states.
- Clear distinction between dashboard snapshot and report output.
- Download expiry and failure recovery.
- Accessible tables with keyboard sorting/filtering.
- Decision 029: Allocation-gap report lives at `/reports/allocation` with filters,
  row table columns Event / Category / Area / Sub-area / Required / Allocated /
  Variance / Status, and a footer TOTAL row (required, allocated, variance,
  Met/Over/Short) matching the filtered summary. `/reports` remains the reports
  hub/catalogue. Demand entry is Spec 06 at `/allocation` only (not a panel on the
  report page). Export control hidden without `reports.allocation.export`.

## Acceptance

- [x] Induction/WWCC compliance report is centre-scoped, permission-tested
  (`reports.compliance.read` / `.export`), and backs live dashboard attention
  counts (no static WWCC placeholder).
- [ ] Complete v1 report/export catalogue is reviewed and every required output is
  reproduced against reconciled fixtures before legacy retirement.
- [ ] Every export is centre-scoped and permission-tested.
- [ ] Large outputs stream or fail with a documented limit.
- [ ] Dashboard contains no unsupported static operational values.
- [ ] Dynamic certificate columns are deterministic and labelled.
- [ ] PDF outputs support required Unicode names and are versioned/audited.
- [ ] Profile-sheet generation records actor, timezone-aware UTC `generated_at`,
  effective centre/timezone context, template and data snapshot; record-bearing
  output remains retrievable as an authoritative artefact for its approved
  retention period.
- [ ] Report/output policy supports centre-level selection from approved options,
  bounded retention and legal holds; with an approved retention schedule, absent
  configuration defaults profile/card outputs to `RECORD` and ad-hoc reports/exports
  to `TRANSIENT`; without that schedule, all generated types use bounded
  `TRANSIENT` handling until classified.
- [ ] Parent-centre/satellite roll-up is explicit in report filters and evidence;
  parent-default inherited scope, narrower/deny overrides and satellite-only
  isolation are tested.
- [ ] Parent/satellite roll-up has a documented scope matrix covering descendant
  inclusion, home-centre ownership and actor permissions; golden tests cover
  parent, satellite and unrelated-centre records.
- [ ] Export access is recorded without logging sensitive row contents.
- [ ] Superseded generated outputs are linked rather than overwritten, and expired
  transient/record-bearing artefacts are cleaned up with auditable, idempotent
  retention processing after expiry and legal-hold checks; held artefacts remain.
- [ ] Intake, temporary-subject, attendance-provenance, card-batch and manifest
  reports have role/redaction rules, bounded outputs and reconciled golden-fixture
  coverage.
- [ ] Decision 029: Met / Over / Short golden cases match row, filtered summary and
  CSV TOTAL; inactive/closed/soft-deleted seva excluded; distinct sevadar once per
  event+area.
- [ ] Decision 029: report rejects writes; filters apply before totals; two-centre
  and parent/satellite isolation hold.
- [ ] Decision 029: export without `reports.allocation.export` denied with no
  partial artefact; authorised export carries checksum, frozen filters and audit
  event; formulas neutralised.

## Plan

1. Catalogue v1 report queries, PDF outputs and expected golden artefacts.
2. Build policy-filtered report selectors/read models.
3. Add CSV/XLSX service with bounds and formula safety.
4. Decision 029 / Plan 25: allocation-gap read model, CSV provenance and frontend
   surface at `/reports/allocation` (hub at `/reports`) consuming Spec 06
   `seva_demand`; first reds in `test_allocation_report.py` and
   `test_allocation_report_export.py`.
5. Add server PDF/template service, policy classification and immutable generation
   metadata.
6. Add explicit parent/satellite and certificate/document status selectors.
7. Replace fixtures with live endpoints.
8. Add golden fixtures, contract tests and browser evidence.
