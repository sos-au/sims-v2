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

- Implemented today: limited Sangat exports and partial dashboard reads; Decision
  029 allocation-gap report at frontend `/reports/allocation`
  (API `/api/v1/reports/allocation` + CSV export with footer TOTAL). Induction and
  WWCC/certificate compliance report at `/reports/compliance` (API
  `/api/v1/reports/compliance` + `/summary` + CSV export). **Sevadar attendance
  report (RPT-01)** at `/reports/attendance` (API `/api/v1/reports/attendance` +
  CSV export with v1 columns and year/quarter/weekday/weekend/area filters;
  permissions `reports.attendance.read` / `.export`). **Seva report (RPT-04)** at
  `/reports/seva` (API `/api/v1/reports/seva` + CSV with dynamic
  `certificate_type.show_on_report` columns; permissions `reports.seva.read` /
  `.export`). **Sevadar list CSV (EXP-01)** on `/sevadars` (`GET
  /api/v1/sevadars/export`; permission `sevadar.export`). **Sangat person list
  CSV (EXP-02)** on `/sangat` (`GET /api/v1/sangat/export`; permission
  `sangat.export`). **Family list CSV (EXP-03)** on `/sangat` Households
  (`GET /api/v1/families/export`; permission `family.export`). **Waitlist CSV (EXP-04)**
  on `/waitlist` (`GET /api/v1/waitlist/export`; permission `waitlist.export`). **Seva
  assignment CSV (EXP-05)** on `/sevadars` (`GET /api/v1/seva/export`; permission
  `seva.export`; distinct from RPT-04). **ID-card register CSV (EXP-06)** on
  `/id-cards` (`GET /api/v1/id-cards/export`; permission `id_cards.export`; distinct
  from Paper Print PDF). **Attendance register CSV (RPT-08)** on `/attendance`
  (`GET /api/v1/attendance/register/export`; permission `attendance.export`;
  distinct from dashboard month-bucket CSV and RPT-01). Demand planning lives
  at `/allocation` (Spec 06). Sidebar **Reports** lands on the `/reports` hub
  (catalogue includes **Sevadar attendance report**, **Seva report**,
  **Allocation report** and **Induction & WWCC compliance**). Dashboard
  WWCC/induction attention uses live
  compliance summary (not static). Paper Print PDF and ID-card register are on
  v2 `main` (PAR-014/015; Spec 05 / Plan 08) — not listed on the `/reports` hub.
  Legacy `/attendance` dashboard month-bucket CSV remains available under
  `attendance.export` (not the RPT-01 or RPT-08 surface).
- Spec 10 Plan step 1 inventory (2026-08-06): v1 catalogue vs v2 `main` compared
  below. Open parity gaps remain under PAR-019 / PAR-026; golden fixtures still
  required before retirement. RPT-01 closed 2026-08-06; RPT-04 closed 2026-08-06;
  RPT-08 closed 2026-08-06; EXP-01 closed 2026-08-06; EXP-02 closed 2026-08-06;
  EXP-03 closed 2026-08-06; EXP-04 closed 2026-08-06; EXP-05 closed 2026-08-06;
  EXP-06 closed 2026-08-06. EXP-08 deferred pending Product-named list surfaces.
- Specified but not implemented: remaining catalogue gaps in
  [v1 catalogue inventory](#v1-catalogue-inventory-plan-step-1), server-generated
  PDF records (Decision 013) and criteria-driven alerts.
- Remaining dashboard fixtures: live-event / allocation cards may still be static
  design placeholders unrelated to certificate expiry.

## v1 catalogue inventory (Plan step 1)

Inventory date: 2026-08-06. Baselines (mainline only — no feature branches):

| Side | Repo | Ref | Commit |
|---|---|---|---|
| v1 Django | `sots-au/sims` | `origin/master` (no `main` branch) | `616ecfa6b7396b5a7e05103944e5d9ca24f2a50b` (`v2.5.0`, 2026-03-29) |
| v2 | `sos-au/sims-v2` | `origin/main` | `8d6c5b4e10e01f9e4320ab9bdc308b46d0406a34` |

Register baseline ID remains `PENDING-FROZEN-DJANGO-BASELINE` until Product/QA
approve a frozen manifest; this inventory cites `origin/master` as the working
mainline evidence source. Card PDF/XLSX generators on non-mainline v1 branches
(e.g. `idcard-generation`) are **out of this catalogue**; v2 Paper Print on
`main` is tracked under PAR-015 / Spec 05, not as a v1-`master` gap.

Status key: **Shipped** = operational outcome on v2 `main`; **Partial** =
surface exists but columns/filters/provenance differ; **Gap** = required for
retirement and missing; **Retired** = Decision 028 (do not rebuild);
**Enhancement** = v2-only / not a v1-`master` retirement gate.

### Named reports and operational views

| ID | v1 surface (`origin/master`) | Format | v2 `main` surface | Status | Gap / notes |
|---|---|---|---|---|---|
| RPT-01 | `AttendanceReport` admin — Sevadar Attendance Report (`reports/admin.py`) | UI + CSV `sevadar_attendance_report.csv` | `/reports/attendance` + `GET /api/v1/reports/attendance` (+ `/export`) | **Shipped** (2026-08-06) | v1 columns (name, phone, email, emergency, suburb, postcode, age, attendance count, status, card ID, seva areas/sub-areas) and filters (date range, year, quarter, weekday ISO 1–7, weekend, seva area). Distinct `business_day` counts. Provenance CSV + TOTP export. Legacy `/attendance` dashboard month-bucket CSV remains separate. |
| RPT-02 | `/reports/report_list/` — unique daily attendances per sevadar in date range | HTML table | No dedicated report; closest is attendance dashboard totals | Gap | Date-range unique-day ranking UI absent from `/reports` hub. |
| RPT-03 | `/reports/todays_count/` — checked-in sevadars today | HTML live view | Attendance dashboard “today” status (partial) | Partial | No dedicated today’s-count report equivalent; not on hub. |
| RPT-04 | `SevaReport` admin — Seva Report with dynamic cert columns | UI + CSV `seva_report.csv` | `/reports/seva` + `GET /api/v1/reports/seva` (+ `/export`) | **Shipped** (2026-08-06) | ACTIVE assignments only. Columns: S.No, Title, First/Last, Centre, Suburb, Category, Seva Area, Team, Role, In seva since, Mobile, Email + dynamic cert number/expiry for `certificate_type.show_on_report` (v1 `add_to_seva_report`). Filters: centre, category, area, sub-area, role, event. |
| RPT-05 | `AllocationReport` admin — demand vs allocated | UI + CSV + TOTAL | `/reports/allocation` + CSV | Shipped | Decision 029 / Plan 25 slice. Notes column and exact admin chrome may differ; outcome Met/Over/Short + TOTAL present. |
| RPT-06 | `Sangat_Attendance` admin headcounts (fixed zones) | UI + `csv_export` via `CustomModelAdmin` | `/sangat-attendance` + `GET /api/v1/sangat-attendance/export` | Partial | Centre/date record and fixed zone set aligned; v2 CSV lacks Centre/State/Day/Total Sangat present on v1 list. Flexible zones remain Spec 07 enhance (PAR-016). |
| RPT-07 | Sevadar profile PDF (`sevamgmt` `export_to_pdf`, xhtml2pdf) | Server PDF | `/sevadars/{id}` + `GET /api/v1/sevadars/{id}/profile/export` | **Shipped** (2026-08-06) | fpdf2 server PDF mirroring profile sections (personal, work, seva history). Provenance headers + TOTP via `sevadar.profile.export`. TRANSIENT stream (Decision 013 RECORD persistence deferred to Plan 08 Pkg 3). Replaces client jsPDF. |
| RPT-08 | Attendance Register admin (`Attendance`) | UI + CSV (`export_as_csv`) | `/attendance` + `GET /api/v1/attendance/register/export` (`attendance_register_*.csv`) | **Shipped** (2026-08-06) | One row per check-in/out. Columns: Attendance/Sevadar/Legacy IDs, names, Centre, Seva Area, Business Day, Start/End, Status (OPEN/CLOSED), Duration, Source, Capture Method, Card Reference, Manual Reason. Filters align with dashboard (centre, from/to, area, sevadar, category). Provenance + TOTP via `attendance.export`. Distinct from dashboard month-bucket CSV and RPT-01. |
| — | Induction / WWCC compliance as dedicated report | — | `/reports/compliance` + CSV + dashboard summary | Enhancement | Not a named v1-`master` report; v2-only. Does not close PAR-019. |

### List / admin CSV exports (`CustomModelAdmin.csv_export` and peers)

| ID | v1 list export (`origin/master`) | v2 `main` | Status | Gap / notes |
|---|---|---|---|---|
| EXP-01 | Sevadar changelist CSV | `/sevadars` + `GET /api/v1/sevadars/export` (`sevadar_list.csv`) | **Shipped** (2026-08-06) | List-aligned filters; columns Legacy ID, First/Last, Gender, Mobile, Email, Status, Role, Centre, Category, Seva Area, Sub-area, In seva since, Initiated, Verified, Sevadar ID. Provenance + TOTP; `sevadar.export`. |
| EXP-02 | Person (Sangat) changelist CSV | `/sangat` + `GET /api/v1/sangat/export` (`sangat_list.csv`) | **Shipped** (2026-08-06) | List-aligned filters; columns Sangat ID, First/Last, Gender, Age, Mobile, Email, Status, Centre, Suburb, Family ID, Is Sevadar, Seva Area, Sevadar ID, On waitlist. Provenance + TOTP; `sangat.export`. |
| EXP-03 | Family changelist CSV | `/sangat` Households + `GET /api/v1/families/export` (`family_list.csv`) | **Shipped** (2026-08-06) | Suburb search filter; columns Family ID, Suburb, State, Postcode, Centre, Sangat/Sevadar counts, Members, Comments. Provenance + TOTP; `family.export`. |
| EXP-04 | Waitlist changelist CSV | `/waitlist` + `GET /api/v1/waitlist/export` (`waitlist_list.csv`) | **Shipped** (2026-08-06) | List-aligned filters (default excludes REMOVED). Columns Queue #, Entry/Sangat IDs, names, gender, birth year, suburb, centre, status, Wednesday/available, transport, caller, contact tries, added, rotation cycle, notes. Provenance + TOTP; `waitlist.export`. |
| EXP-05 | Seva assignment changelist CSV (`SevaAdmin`) | `/sevadars` + `GET /api/v1/seva/export` (`seva_assignment_list.csv`) | **Shipped** (2026-08-06) | Distinct from RPT-04: ACTIVE/CLOSED/INACTIVE (soft-deleted excluded); no cert columns. Columns Seva/Sevadar/Legacy IDs, names, Centre, Category, Area, Sub-area, Role, Status, Start/End, Event, Comments. Filters: centre, category, status, role, seva area, event, search. Provenance + TOTP; `seva.export`. |
| EXP-06 | ID-card register changelist CSV (`Sevadar_IDCardAdmin`) | `/id-cards` + `GET /api/v1/id-cards/export` (`id_card_list.csv`) | **Shipped** (2026-08-06) | List-aligned filters (centre, several statuses, q, sevadar); Active sevadars only unless one sevadar is chosen. Columns Card ID, Sevadar ID, SIMSv1_Sevadar_ID, First/Last Name, Centre, Status (plain words), Issued, Handed Over At, Handed To (plain words), Handover Details, Comments; times in the database centre's zone. Header lines `# Generated` and a readable `# Filters`. Soft-deleted persons excluded. Provenance + TOTP; `id_cards.export`. Distinct from Paper Print PDF. |
| EXP-07 | Sevadar Availability changelist CSV | Runtime removed | Retired | Decision 028 / Plan 24 — do not rebuild |
| EXP-08 | Certificates / documents / other `CustomModelAdmin` lists | No generic list CSV | Deferred | No Product-named centre-wide certificate/document list UI; compliance CSV covers WWCC ops. Bound feature exports as Product names them. |

### Explicitly out of v1-`master` catalogue (do not treat as PAR-019 gaps)

| Item | Why |
|---|---|
| Rotation / master-tour XLSX | ENH-011 / Spec 09 — absent from Django `master` |
| Audit log CSV/JSON | Spec 12 / Plan 10 — v2 security enhancement |
| Tour EOI Excel | Spec 21 / Plan 13 — Decision 024; not on Django `master` inventory |
| Recurring contact audience exports | ENH-009 / Spec 22 |
| Badgy XLSX / fold duplex / PVC gate | Spec 05 / 23; Badgy not on Django `master` |
| Attendance provenance / intake reports | Spec 07 / Plan 09 — enhancement after base catalogue |
| Saved report definitions | Spec 10 post-parity |

### Gap summary for PAR-019 / PAR-026

**PAR-019 (operational reports) — still open.** Shipped on hub: sevadar
attendance (RPT-01), seva report (RPT-04), allocation, compliance (enhancement).
Partial off-hub: sangat headcount export, today’s attendance. **Gaps blocking
retirement:** RPT-02 (date-range unique attendance list UI — note RPT-01 already
counts distinct days per sevadar), dedicated RPT-03 today’s count if Product
keeps it as a required outcome. **RPT-07** server profile PDF shipped 2026-08-06;
PAR-018 RECORD persistence remains Plan 08 Pkg 3.

**PAR-026 (CSV/list exports) — still open.** Shipped: sevadar attendance report
CSV (RPT-01), seva report CSV (RPT-04), **attendance register CSV (RPT-08)**,
**sevadar list CSV (EXP-01)**, **sangat person list CSV (EXP-02)**, **family list
CSV (EXP-03)**, **waitlist CSV (EXP-04)**, **seva assignment CSV (EXP-05)**,
**ID-card register CSV (EXP-06)**, attendance dashboard CSV, sangat-attendance,
allocation, compliance CSVs (+ rotation/audit as non-parity). **Gaps:** EXP-08
deferred (no Product-named certificate/document list UI; compliance CSV covers
WWCC ops).

Next after this inventory: RPT-02 / RPT-03 as Product prioritises; Plan
steps 2–3 and 8 — selectors, shared CSV safety, and golden fixtures per required
ID above. Prefer feature-page downloads for list CSVs; add hub entries only where
operators expect a named report.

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
- [x] Plan step 1: v1 report/export catalogue inventoried against Django
  `origin/master` and v2 `origin/main` (see
  [v1 catalogue inventory](#v1-catalogue-inventory-plan-step-1)); PAR-019 /
  PAR-026 gaps marked.
- [ ] Every required catalogue output (non-Retired, non-Enhancement) is
  reproduced against reconciled golden fixtures before legacy retirement.
- [ ] Every export is centre-scoped and permission-tested.
- [ ] Large outputs stream or fail with a documented limit.
- [ ] Dashboard contains no unsupported static operational values.
- [x] Dynamic certificate columns are deterministic and labelled
  (RPT-04 / `/reports/seva`; `certificate_type.show_on_report`).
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

1. [x] Catalogue v1 report queries, PDF outputs and expected golden artefacts
   (inventory table above; golden fixtures remain step 8).
2. Build policy-filtered report selectors/read models for open RPT-/EXP- gaps
   (priority: RPT-02 / RPT-03 as Product prioritises; EXP-08 when Product
   names a certificate/document list). RPT-01, RPT-04, RPT-07 and RPT-08 shipped
   2026-08-06. EXP-01–06 list CSVs shipped 2026-08-06. **Next slice: RPT-02**
   (or Product-named EXP-08 / RPT-03).
3. Add CSV/XLSX service with bounds and formula safety (Plan 08 Package 3
   patterns).
4. [x] Decision 029 / Plan 25: allocation-gap read model, CSV provenance and
   frontend surface at `/reports/allocation` (hub at `/reports`) consuming Spec 06
   `seva_demand`; first reds in `test_allocation_report.py` and
   `test_allocation_report_export.py`.
5. [x] Server PDF for sevadar profile (RPT-07) with TRANSIENT provenance headers;
   shared RECORD template runtime and immutable artefact (full PAR-018) remain Plan
   08 Package 3.
6. Add explicit parent/satellite and certificate/document status selectors.
7. Replace remaining dashboard static fixtures with live endpoints.
8. Add golden fixtures, contract tests and browser evidence per catalogue ID.
