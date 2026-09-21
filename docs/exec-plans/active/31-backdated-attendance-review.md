# Backdated attendance review and approval

Status: Draft
Owner: Lead developer
Approvers: Product
Date: 2026-09-05
Authority/spec: none yet — this plan requests one; Spec 07 owns attendance
Scope label: enhancement
Approval evidence: none. Raised from a UAT request on 2026-09-05 for a review
queue over attendance recorded well after the fact.
Supersedes: none
Superseded by: none
Feature branch: not yet created

## Purpose

Manual attendance can be recorded for any past date. Nothing currently marks an
entry that arrives long after the event, so a mistyped or fabricated date is
indistinguishable from an ordinary correction.

Flag each attendance record created more than a configurable number of days
after its business day, count those records on the attendance dashboard, and
give an authorised reviewer one screen to approve or discard them in bulk.

## Progress

- [ ] Baseline/reproduction captured.
- [ ] Spec approved.
- [ ] Package 1 complete: schema, setting and permission.
- [ ] Package 2 complete: service and flag evaluation.
- [ ] Package 3 complete: routes and contract.
- [ ] Package 4 complete: dashboard card and review dialog.
- [ ] Independent QA complete:
- [ ] Rerun complete:
- [ ] Handoff complete.

Update each checkpoint. Unchecked till evidence exist.

## Discoveries

- Voiding already exists and already satisfies "discard" and "exclude from all
  counts". `void_attendance` sets `deleted_at` and `void_reason`, preserves
  provenance and audits as `attendance.void`. The dashboard filter builder opens
  with `att.deleted_at IS NULL`, so exclusion needs no new code. Discard is a
  bulk wrapper over the existing path, not a new mechanism.
- `attendance.correct` and `attendance.void` are audit action codes, not
  permissions. The permission catalogue holds only `attendance.read`, `.write`,
  `.delete` and `.export`.
- `SystemSetting.value_int` carries `CheckConstraint("value_int >= 0 AND
  value_int <= 100")`, written for a percentage. A day count above 100 needs
  that constraint widened first.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-09-05 | Discard voids rather than deletes. | Attendance is reportable data with an existing void path that preserves provenance. A hard delete is irreversible and silently changes past reports. | Discarded rows remain queryable for audit and stay out of counts. |
| 2026-09-05 | Store the threshold in `system_setting`, key `attendance_backdated_days`, default 15. | Mirrors `duplicate_matching.py`. Changing the value is a settings edit, not a code change or redeploy. | A settings surface is needed, or the value is only changeable by SQL. |
| 2026-09-05 | Approval uses a new `attendance.approve` permission. | `attendance.write` is held by Coordinators, who record the entries; approving one's own backdated entry defeats the review. `attendance.delete` is a different act. Precedent exists in `id_cards.template.approve`. | One more permission to seed and grant. |
| 2026-09-05 | The flag is a stored column set at insert, not derived on read. | Requested explicitly. A derived rule would reclassify old records as time passes. | A record stays flagged until approved or discarded, however old it becomes. |
| 2026-09-05 | Existing rows are not backfilled. | They predate the review process; flagging them retrospectively creates a queue that carries no meaning. | The card starts at zero. Historical backdated entries are never reviewed. |

## Non-goals

- Retrospective review of attendance recorded before this ships.
- Per-centre threshold overrides. The setting is global; the per-centre pattern
  from `duplicate_matching` is available later if Product wants it.
- Editing the threshold from the UI. This plan seeds the value; a settings
  screen entry is follow-up work.
- Any change to the sangat headcount attendance path.
- Notification or escalation when the queue grows.

## Context and Contracts

- `sevadar_attendance` gains `back_dated BOOLEAN NOT NULL DEFAULT 0`, indexed.
- `system_setting` gains the row `attendance_backdated_days = 15`.
- Permission catalogue gains `attendance.approve`, granted to the privileged
  role set that already holds `attendance.delete`.
- New routes under the existing `/attendance` dashboard router, centre-scoped by
  the same access rules as the dashboard:
  - `GET /attendance/backdated` — count and page of flagged records.
  - `POST /attendance/backdated/approve` — clears the flag for the given ids.
  - `POST /attendance/backdated/discard` — voids the given ids with a reason.
  - `GET /attendance/backdated/export` — CSV of the flagged records.
- Generated contract artefacts are regenerated in the same commit as the routes.

## Ordered Packages

### Package 1 — schema, setting, permission

- Prerequisite: none.
- Allowed: `app/alembic/versions/0125_*.py`, `app/models/attendance.py`,
  `app/models/role_enum.py`.
- No-touch: routes, services, frontend.
- First failing command: `pytest app/tests/test_backdated_attendance.py -q`,
  expected `ImportError`/`AttributeError` — `back_dated` does not exist.
- Implementation: add the column with a server default, index it, seed the
  setting row and the permission. No data pass over existing rows.
- Verify: `alembic upgrade head` then `alembic downgrade -1` then
  `alembic upgrade head`; expected clean both ways with triggers intact.
- Recovery: downgrade drops the column; the setting and permission rows are
  removed by the same downgrade.

### Package 2 — service and evaluation

- Prerequisite: Package 1.
- Allowed: `app/services/backdated_attendance.py`, `app/api/routes/attendance.py`
  insert path only.
- First failing command: `pytest app/tests/test_backdated_attendance.py -q`,
  expected failures on threshold read, boundary and bulk helpers.
- Implementation: `backdated_days(db)`, `is_backdated(business_day, today, days)`,
  `approve(db, ids, actor)`, `discard(db, ids, reason, actor)`. Set the flag when
  a record is inserted.
- Verify: same command, expected all green, including the exact boundary — a
  record exactly N days old is not flagged, N+1 is.

### Package 3 — routes and contract

- Prerequisite: Package 2.
- Allowed: `app/api/routes/attendance.py`, `app/services/audit_registry.py`,
  `packages/api-contracts/*`.
- First failing command: `pytest app/tests/test_backdated_attendance_api.py -q`,
  expected 404 on the new paths.
- Implementation: the four routes, centre scoping, permission dependencies,
  audit entries for approve; discard records the existing `attendance.void`.
- Verify: `python scripts/verify_api_contract.py` PASS after `--write` and
  `npm run contract:generate`.

### Package 4 — dashboard card and dialog

- Prerequisite: Package 3.
- Allowed: `apps/frontend/src/app/(app)/attendance/page.tsx`,
  `apps/frontend/src/components/attendance/*`, `apps/frontend/src/lib/attendance-api.ts`.
- No-touch: backend.
- First failing command: `npm run typecheck`, expected unknown hook.
- Implementation: fourth stat card showing the flagged count, clickable when
  non-zero; dialog listing the records with a select-all checkbox, per-row
  checkboxes, Approve, Discard and Download CSV. Approve and Discard are hidden
  without the matching permission.
- Verify: `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`.

## Concrete Steps

1. Write the red tests for the service and the boundary.
2. Package 1: migration, model column, permission catalogue entry.
3. Package 2: service, then set the flag on insert.
4. Package 3: routes, audit registry, contract regeneration.
5. Package 4: stat card, dialog, CSV download.
6. Full local gate, then independent QA.

## Validation

- Focused: `apps/backend`, `.env.test`,
  `uv run --locked --env-file .env.test pytest app/tests/test_backdated_attendance.py -q`
  — expected all pass, including the N and N+1 boundary.
- Broader: `apps/backend`, `.env.test`,
  `PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest -q`
  — expected zero failures; `ruff check .`, `ruff format --check .`,
  `mypy app` clean.
- Migration/runtime: `apps/backend`,
  `uv run --locked --env-file .env.test alembic upgrade head`, then
  `downgrade -1`, then `upgrade head` — expected clean, `PRAGMA integrity_check`
  ok and the trigger count unchanged.
- Browser/visual: `/attendance` at 1440px and 768px. Record a backdated entry,
  confirm the card increments, open the dialog, select all, approve, confirm the
  count returns to zero and the record remains in the list.
- Security/performance: the list endpoint is paginated and centre-scoped; a user
  without `attendance.approve` receives 403 from the approve route, and the
  button is absent from the UI.
- Independent QA: target SHA recorded at handoff; report under
  `docs/role-reviews/`; rerun the broader gate.

## Recovery

The migration is a single `add_column` with a server default plus two seeded
rows, so a partial failure leaves no half-written data. `downgrade -1` removes
the column, the setting and the permission.

Approve is idempotent — clearing an already-clear flag changes nothing. Discard
is not: it voids, and un-voiding is a separate manual act, so the dialog
confirms before discarding and the count of affected rows is reported back.

No feature flag. If the card proves noisy the threshold can be raised in
`system_setting` without a deployment, which reduces the queue immediately
without touching already-flagged rows.

## Artefacts and Interfaces

- Migration `0125_attendance_backdated_flag`.
- `app/services/backdated_attendance.py`.
- Routes under `/api/v1/attendance/backdated`.
- `packages/api-contracts/openapi.json` and `openapi-types.ts`.
- `apps/frontend/src/components/attendance/backdated-review-dialog.tsx`.

## Final Evidence

Not started. To be completed at handoff with delivered behaviour, the exact
commands and results, QA disposition, residual risk, any skipped checks and
follow-up work.
