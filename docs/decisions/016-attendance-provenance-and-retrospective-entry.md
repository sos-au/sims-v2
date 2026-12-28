# Decision 016: Attendance Provenance and Retrospective Entry

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Security, Attendance Operations, QA, Product
Accepted: 2026-07-29 user approval with Spec 00 and Plans 16/17/18.
Related: Decisions 022 and 024
Amended: 2026-12-23 (capture methods for v1 rows; see the amendment below)

## Decision Requested

Split card-scan, manual, imported attendance. For security, ops follow-up, role-based retrospective controls.

## Proposed Direction

- Store immutable server-assigned `capture_method`:
  - `CARD_SCAN`: server-validated active ID-card/QR scan or active temporary-card assignment. Subject kind recorded separately.
  - `MANUAL_ENTRY`: operator-created or corrected entry.
  - `IMPORT`: migration or approved batch import.
- Attendance target = explicit permanent sevadar or temporary attendance subject. Temporary-card possession = provisional evidence, not confirmed person identity.
- Keep `event_at` separate from `recorded_at`. Both timezone-aware UTC instants. Centre-local business date derived for reports.
- Link card scans to card/token evidence where available, imports to import batch, manual entries to operator + reason + request/audit context. Scan without server-validated card/assignment evidence = rejected.
- No inferring current provenance from millisecond precision. Legacy timestamp precision may make classified `LIKELY` result with evidence. Ambiguous rows stay `UNKNOWN` and reviewable. `UNKNOWN` not fourth capture method.
- Configure normal retrospective window per centre/role, e.g. seven or ten days. Entries outside need dedicated permission + reason + audit event.
- Clients cannot submit `CARD_SCAN` or `IMPORT` as normal form value. Each method issued by its trusted server path.
- Corrected manual entry = append-only replacement linked to original event. Does not overwrite or relabel original provenance.
- Imports use source issuer, stable logical row/event key, event correlation for idempotency. Revision + content hash describe supersession/conflict evidence. Corrected rows supersede prior revisions explicitly.
- Report manual-entry frequency by operator, centre, sevadar, period as ops control. Review signal, not automatic misconduct proof.

## Migration

- Map current `QR` rows to `CARD_SCAN` only where scan evidence reliable.
- Map `MANUAL` rows to `MANUAL_ENTRY` where entry provenance exists.
- Map `LEGACY` rows to `IMPORT`. Keep source batch and confidence.
- Keep temporary-subject attendance until reviewed subject link or promotion. Never force unresolved rows into permanent sevadar.
- Never rewrite ambiguous history silently. Keep original fields and evidence.
- Manual corrections keep original row, create linked replacement or reversal with actor, reason, correlation evidence.

## Acceptance Evidence

- Capture method cannot change through ordinary attendance editing.
- Card-scan, manual, import paths make distinct audit/evidence shapes.
- Temporary and permanent attendance subjects share one service with explicit centre scope, assignment/session uniqueness, subject-link history.
- RBAC window tests cover normal, boundary, over-limit, future, unauthorised retrospective entries.
- Reports identify provenance and operator concentration without leaking secrets.
- Historical classification makes counts, confidence, unresolved cases.

## Amendment 2026-12-23: Capture methods for v1 rows

Owner decisions, 2026-12-22 and 2026-12-23. The text above stays as approved. Where
it disagrees with this amendment for v1 rows, this amendment wins.

1. A fourth capture method, `LEGACY_INITIAL`, marks the v1 rows that v1's own
   `initial_migration` script loaded.
2. v1 stored no capture method. The v1 migration reads it from each row, in this
   order. This replaces "Map `LEGACY` rows to `IMPORT`" under Migration.
   - A start time with fractional seconds is `CARD_SCAN` (v1 QR check-in).
   - A row that a user created inside one of that user's v1 import runs
     (`configmgmt_dataimport`, created to updated) is `IMPORT`.
   - A row that `initial_migration` created is `LEGACY_INITIAL`.
   - Every other row is `MANUAL_ENTRY`.
3. v1 rows keep `source = LEGACY`, so that value still finds every v1 row.
   Classification confidence on v1 rows stays `UNKNOWN`.
4. Screens, exports and the activity log use the same words for each method:
   `CARD_SCAN` "ID Card/QR Code", `MANUAL_ENTRY` "Manual attendance", `IMPORT`
   "CSV import", `LEGACY_INITIAL` "Legacy - initial migration".
