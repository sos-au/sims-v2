# Reports, Dashboards and Exports

Status: Approved
Primary scope label: parity/enhancement
Target phase: v1 parity
Approval evidence: User approved Spec 10 to proceed on 2026-07-31.
Demand/report gate: Decision 029 and this Spec 10 slice are accepted for Plan 25's
adapter/report work. Decision 025 remains `Review` and gates canonical staffing writes.
Retirement dependency: Decision 028 removes availability report fields only after
acceptance and AV-04-04 `RETIREMENT_ACTIVE`; current approved report contract remains
unchanged until both gates.

## Outcome

Operators can answer every v1 operational question required for legacy retirement
and export exactly the authorised data they need without relying on raw SQL,
hard-coded dashboard fixtures or unbounded memory loads. Enhancements continue after
parity.

## Implementation Status

- Implemented today: limited attendance/Sangat exports and partial dashboard
  reads.
- Specified but not implemented: complete v1 report/export catalogue,
  allocation/demand reporting, server-generated PDF records and criteria-driven
  alerts.
- Known gap: placeholder/static dashboard values must not be treated as
  authoritative operational data.

## Scope

- Attendance register and trends.
- Complete v1 report/export catalogue before retirement, with golden fixtures for
  each required output.
- Seva/assignment report with dynamic certificate columns.
- Today's count and event/area summaries.
- Allocation/demand report.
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

## UX

- Explicit filter summary and result count.
- Loading, empty, error, retry and export-progress states.
- Clear distinction between dashboard snapshot and report output.
- Download expiry and failure recovery.
- Accessible tables with keyboard sorting/filtering.

## Acceptance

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

## Plan

1. Catalogue v1 report queries, PDF outputs and expected golden artefacts.
2. Build policy-filtered report selectors/read models.
3. Add CSV/XLSX service with bounds and formula safety.
4. Add server PDF/template service, policy classification and immutable generation
   metadata.
5. Add explicit parent/satellite and certificate/document status selectors.
6. Replace fixtures with live endpoints.
7. Add golden fixtures, contract tests and browser evidence.
