# Reports, Dashboards and Exports

Status: Draft
Primary scope label: parity/enhancement
Target phase: v1 parity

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
- Server-generated PDF profile sheets and ID cards from versioned templates.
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
- Export scope is frozen and recorded at generation time.
- Every authoritative export stores a bounded row/field snapshot or equivalent
  revision/hash; live-stream exports are labelled explicitly as non-authoritative.
- Generated PDF records retain template version, actor, effective data snapshot,
  generated timestamp and output checksum.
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
- [ ] Profile-sheet generation records who generated it, when, with which template
  and which data snapshot; output remains retrievable as an authoritative artefact.
- [ ] Parent-centre/satellite roll-up is explicit in report filters and evidence.
- [ ] Parent/satellite roll-up has a documented scope matrix covering descendant
  inclusion, home-centre ownership and actor permissions; golden tests cover
  parent, satellite and unrelated-centre records.
- [ ] Export access is recorded without logging sensitive row contents.
- [ ] Intake, temporary-subject, attendance-provenance, card-batch and manifest
  reports have role/redaction rules, bounded outputs and reconciled golden-fixture
  coverage.

## Plan

1. Catalogue v1 report queries, PDF outputs and expected golden artefacts.
2. Build policy-filtered report selectors/read models.
3. Add CSV/XLSX service with bounds and formula safety.
4. Add server PDF/template service and immutable generation metadata.
5. Add explicit parent/satellite and certificate/document status selectors.
6. Replace fixtures with live endpoints.
7. Add golden fixtures, contract tests and browser evidence.
