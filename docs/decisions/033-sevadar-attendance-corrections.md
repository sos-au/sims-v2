# Decision 033: Sevadar Attendance Corrections

Status: Accepted
Superseded in part by: Decision 041 (2026-11-13)
Date: 2026-08-30
Owner: Lead developer
Approvers: Attendance Operations (Jaz), Security, Product
Related: Decisions 016, 018, 022; Spec 10 attendance reports

## Decision

**Do not add PATCH or hard DELETE on `sevadar_attendance`.** Use explicit
**void** and **correct (supersede)** flows that keep the original row, require a
mandatory reason, are permission-gated, and emit audit events. List/report
queries continue to count only active rows (`deleted_at IS NULL`).

### Void

- **API:** `POST /sevadars/{id}/attendance/{attendance_id}/void`
- **Permission:** `attendance.delete` — centre admin only (not coordinators).
- **Scope:** all capture sources (manual, QR, import, legacy).
- **UI label:** “Void” (centralised in `attendance-labels.ts` for rename).

### Correct

- **API:** `POST /sevadars/{id}/attendance/{attendance_id}/correct`
- **Permission:** `attendance.write`
- **Scope:** all capture sources; replacement row is `MANUAL_ENTRY`.

This implements the correction rule from Decision 016: corrected entry is an
append-only replacement linked to the original; original provenance is never
rewritten.

### Void (remove from operational counts)

- **Use when:** the session should not count at all (duplicate, wrong person,
  test entry).
- **API:** `POST /sevadars/{id}/attendance/{attendance_id}/void`
- **Body:** `{ "reason": "<non-empty, max 500>" }`
- **Permission:** `attendance.delete` — centre admin only.
- **Effect:** set `deleted_at` on the row; store `void_reason`; leave
  `source`, `capture_method`, and event timestamps unchanged.
- **Audit:** `attendance.void` on `sevadar_attendance` with reason in
  `new_value` / dedicated field.

### Correct (supersede with a replacement row)

- **Use when:** the session happened but start/end time (or optional seva area)
  was wrong.
- **API:** `POST /sevadars/{id}/attendance/{attendance_id}/correct`
- **Body:** `{ "reason": "...", "start_time"?: ..., "end_time"?: ... }`
- **Permission:** `attendance.write` within centre scope (same gate as manual
  record). Retrospective window limits from Decision 016 may tighten this
  later per role; defer window enforcement to a follow-on unless ops need it
  for launch.
- **Effect:**
  1. Insert a new `sevadar_attendance` row with `capture_method = MANUAL_ENTRY`,
     `source = MANUAL`, corrected times, and `corrects_attendance_id` pointing
     at the original.
  2. Mark the original row inactive: `deleted_at`, `superseded_by_id` → new
     row, preserve original provenance fields.
- **Audit:** `attendance.correct` recording actor, reason, old row id, new row
  id, and changed fields.

### Out of scope for first slice

- In-place PATCH of timestamps or provenance.
- Sangat aggregate headcount (`sangat_attendance`) — already has PATCH; separate
  product surface.
- Surfacing superseded rows in the operator UI (audit explorer / support tooling
  only).

## Consequences

- Operators get void + correct on the sevadar Attendance tab; no silent
  overwrite.
- Dashboards, reports, and exports that already filter `deleted_at IS NULL`
  automatically exclude voided/superseded rows.
- Recovery is by audit trail and retained rows, not a recycle bin.
- `attendance.delete` becomes a real operational permission (centre admins only
  by default); document in role templates.

## Migration

- Add nullable `void_reason`, `superseded_by_id`, `corrects_attendance_id` on
  `sevadar_attendance` (reuse existing `deleted_at` for inactive state).
- Register `attendance.void` and `attendance.correct` in `audit_registry`.
- OpenAPI + frontend hooks for void/correct on sevadar profile attendance list.

## Acceptance Evidence

- Void and correct reject empty reason (422).
- Void without `attendance.delete` returns 403; correct without `attendance.write`
  returns 403.
- After void, row absent from sevadar attendance list and dashboard counts;
  `attendance.void` audit present with reason.
- After correct, list shows one active row with new times; original row inactive
  with `corrects_attendance_id` / `superseded_by_id` link; `attendance.correct`
  audit present.
- Void and correct work on all capture sources (manual, QR, import, legacy).

## Approval evidence

- Jaz (Attendance Operations): UI label “Void”; `attendance.delete` admin-only;
  void permitted on all record sources including imports.
