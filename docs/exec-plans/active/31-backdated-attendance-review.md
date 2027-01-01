# Manual attendance review queue and role permissions

Status: Active
Owner: Lead developer
Approvers: Product
Date: 2026-11-13
Authority/spec: [Spec 07](../../product-specs/07-attendance-qr.md) owns attendance
Scope label: enhancement/security
Approval evidence: Owner approved the design on 2026-11-13 after an access
review. This plan keeps number 31 and replaces the earlier draft, which
proposed a back-dated flag on the attendance table.
Supersedes: none
Superseded by: none
Feature branch: feat/attendance-permissions

## Purpose

An access review on 2026-11-13 found four gaps:

- A shared gate account held a full desk role and could edit profiles and
  families. It needs to scan QR codes and do nothing else.
- One permission, `attendance.write`, covered QR scans, manual entry, imports
  and corrections. A role could not get one without the others.
- Data-entry users could record attendance for any past date with no check.
- New users received the VIEWER role on creation.

This plan delivers the manual attendance review queue and the role and
permission changes the queue depends on:

1. New users get no role.
2. `attendance.write` splits into five permissions, so each act is a separate
   grant.
3. A built-in `QR_CHECKIN` role with a QR-only screen.
4. The role dialog gives a role at several centres, or at all centres including
   centres added later, in one save.
5. A manual entry that is too old, or that is over the person's daily cap, waits
   for approval. It does not show or count until an approver approves it.


This plan moves to `completed/` after the branch merges and QA is accepted.

## Progress

- [x] Baseline/reproduction captured: access review findings recorded above.
- [x] Design approved by the owner, 2026-11-13.
- [x] Package 1 complete: permission split migration.
- [x] Package 2 complete: route gates and QR photo access.
- [x] Package 3 complete: no default role, QR-only shell.
- [x] Package 4 complete: all-centres and multi-centre grants.
- [x] Package 5 complete: review queue rules and storage.
- [x] Package 6 complete: role centre editing.
- [x] Package 7 complete: approve and reject.
- [x] Package 8 complete: approval dialog, approvals page and settings card.
- [x] Package 11 complete: limit switches and approver comments (owner
  decisions of 14 Nov).
- [ ] Independent QA complete:
- [ ] Rerun complete:
- [ ] Handoff complete.

Update each checkpoint. Unchecked till evidence exist.

## Discoveries

- `attendance.write` gated manual record, manual check-out, correct, QR
  check-in and check-out, every import write route, temporary-subject writes and
  the v1 role map. Splitting it touches routes in four modules.
- QR preview and resolve needed `sevadar.read`, photos needed `sevadar.read`
  and the centre list needed `centre.read`. A QR-only role therefore needed
  server changes, not only a new permission. The check-in screen itself calls
  only the QR preview, check-in and check-out routes plus the photo.
- A non-national grant with no centre grants nothing. An all-centres grant
  needed a stored flag rather than a null centre, so an old no-centre grant
  stays inert.
- `SystemSetting.value_int` is constrained to 0 to 100. That range suits both
  new settings, so the constraint stays.
- The activity log shows every action to anyone with `audit.read`. It cannot
  hide actions per permission, so audit permissions are out of scope.

## Decision Log

| Date | Decision | Reason | Consequence |
|---|---|---|---|
| 2026-11-13 | Queue entries in a separate `attendance_review_entry` table. Do not add a pending state or a back-dated-only flag to `sevadar_attendance`. | A pending entry must never appear in a count, total, report, export, dashboard or profile. Every count already reads `sevadar_attendance` with `deleted_at IS NULL`, so a row that does not exist there cannot be counted. This follows the import pattern: stage, review, publish. | Approval writes the attendance row. The entry stays as the record of who approved what. |
| 2026-11-13 | Two triggers send a manual entry to the queue: the entry is more than N days back, or it is the person's (N+1)th directly saved manual entry that day. | Manual entry is for forgotten or lost cards, so few manual entries should be old or numerous. | Both apply to manual entry only. Days back use the centre's today and business day. The daily count covers the person's direct manual saves across all centres, in the centre's today. |
| 2026-11-13 | Settings keys `attendance.manual.max_days_back` and `attendance.manual.max_entries_per_day`. Both default to 10, integers 0 to 100. | One system-wide value each, editable by a national admin without a deploy. The existing 0 to 100 constraint fits. | 0 on the day limit queues every entry before today. 0 on the cap queues every manual entry. |
| 2026-11-13 | Holders of `attendance.approve` at the centre are never queued and have no cap. A back-dated entry from them saves at once with `back_dated = 1` and a DIRECT, APPROVED review entry. | An approver queuing their own entry would only approve it themselves. The record of the act is kept. | A person cannot decide their own queued entry. The reason stays optional for approvers. |
| 2026-11-13 | Edits, imports and QR scans never queue. | The queue exists to review hand-typed entries. Corrections, import publishing and QR scans have their own controls. | Queued entries do not add to the daily count. `back_dated` is set on approved and direct rows when days back exceed the limit. For the attendance row's `back_dated`, replaced on 2027-01-01 (see the last row). |
| 2026-11-13 | Split `attendance.write` into `attendance.qr`, `.manual`, `.import`, `.edit` and `.approve`. Remove `attendance.write`. | Each act becomes a separate grant. | Roles that recorded attendance get `qr` and `manual` only. Roles that also held `attendance.delete` (the admin roles) also get `import`, `edit` and `approve`. COORDINATOR and custom roles that held `attendance.write` lose correct and import. The v1 role map gives Checkin, Data Entry and Seva Desk `qr` and `manual`. |
| 2026-11-13 | Add the built-in `QR_CHECKIN` role (label "QR check-in") holding `attendance.qr` only. A user whose only permission is `attendance.qr` sees only the check-in screen. | The shared gate account needs to scan and nothing else. | QR preview and resolve accept `sevadar.read` or `attendance.qr`. Check-in and check-out need `attendance.qr`. A QR-only user may load a sevadar's current profile photo (`profile` and `thumbnail` only). The centre list is not fetched. |
| 2026-11-13 | New users get no role. VIEWER loses `is_default`. | Least privilege. | The user-create response keeps `default_role` and always returns null. Existing grants are unchanged. |
| 2026-11-13 | Add `user_centre_role.all_centres`. An all-centres grant covers every active centre at request time and every centre added later. | Giving the gate account one role per centre would miss new centres. | Only built-in non-national roles can be given at all centres, and only by a user with national `role.assign`. A user holding such a grant is managed only by users who can manage national users. |
| 2026-11-13 | The role dialog has an all-centres box above a centre list, and an edit mode for roles the user already holds. | An admin must see when a role will reach every centre, and must be able to change a role's centres in one save. | One save is one transaction with one audit row per grant. Removals follow the existing revoke rules. National roles and centre-owned custom roles stay add-only. |
| 2026-11-13 | Audit codes `attendance.review.submit`, `.approve`, `.reject`, `attendance.backdated.record_direct` and `attendance.review_settings.update`. No change to audit permissions. | Every step needs a log row. Audit permission redesign is a separate piece of work. | Redesign of audit permissions for all centres is backlog. |
| 2026-11-14 | Owner: the limits are never shown to the person entering attendance. Generic dialog copy; 409 detail has code, message and two flags; submitter views return limit fields as null; the settings GET needs `attendance.approve` or `role.manage`. Approvers still see why an entry was flagged. | Submitters could tune entries to the limits. | Recorded in Decision 041. |
| 2026-11-14 | The approvals list covers every centre the approver can act on, whatever the centre switcher says. The Waiting table stays a table with a sticky Decision column on phones. `back_dated` records lateness at submission and is not recalculated at approval. | Lead rulings. | Recorded in Decision 041. |
| 2026-11-14 | Owner: each limit has its own "No limit" box. Both limits are off after the upgrade, with the numbers at 10 and 10. Storage is two new `system_setting` rows, `attendance.manual.max_days_back_enabled` and `attendance.manual.max_entries_per_day_enabled`, holding 0 or 1. A missing row means off. | A centre may not want any limit. The table check (0 to 100, NOT NULL) already fits 0 and 1, so no table change is needed. | A greyed number that is empty or invalid does not block the save. The page sends the last valid stored number. Recorded in Decision 041. |
| 2026-11-14 | Lead ruling: when the day limit is off, no entry counts as back-dated. `back_dated` is false and an approver's own old save writes no DIRECT review row. For the attendance row's `back_dated`, replaced on 2027-01-01 (see the last row); the review entry flag and the DIRECT rule still hold. | A flag for a limit that is off would mislead. | An approver's old saves lose the flag while the limit is off. |
| 2026-11-14 | `GET /attendance/review-entries/count` returns `waiting` and `queue_on`. While both limits are off, "Attendance Approvals" shows in the menu only to holders of `attendance.approve`. | Desk users have no queue to use while it is off. `queue_on` shows no numbers, so the limits stay private. | Approvers still see the menu item, the badge and the Waiting list, and can approve or reject entries that wait. |
| 2026-11-14 | Owner: approve takes an optional comment and reject keeps its required comment (5 to 500 characters). Both have the box "Show this comment to the person who sent it", unticked by default. `share_note: true` with no comment returns 422. | Approvers need to give a reason sometimes and keep a note at other times. | A comment that is not shared is null in "Sent by me" and in the manual-entry submitter view. It stays on the entry and in the activity log. Approvers have no decided-entries list. |
| 2026-11-14 | An approve comment of 1 to 4 characters shows "Write at least 5 characters, or clear the comment." "Approve selected" (bulk) takes no comment. A rejected entry with no shared comment shows "Rejected" and "Ask an approver if you need the reason." to the sender. | Implementation detail within the owner decisions. | Bulk approval stays one tap per selection. |
| 2026-11-14 | Owner: no centre-specific data in committed docs, commit messages or the pull request. | Account names and centre notes do not belong in the repository. | The plan states the generic rule. Pre-existing centre wording was removed from this plan and Decision 041. |
| 2027-01-01 | Owner: "Back-dated" on an attendance row marks every manual entry dated before the centre's day it was saved, or sent for approval, whatever the settings. A correction keeps the label of the row it replaces, and a row that replaces another row shows "Modified". | The label and the approval queue are two separate rules. | The queue, the review entry flag and the DIRECT record keep the day limit. Migration 0172 labels saved manual rows. Recorded in a dated note in Decision 041. |

## Non-goals

- Day-of-week entry rules.
- Notifications pushed to the submitter. They see the outcome on a "Sent by me"
  tab.
- Changes to a live centre database. Real user and custom-role changes are owner
  follow-ups after deployment.
- Changes to audit permissions or the activity log.
- Approval for edits, imports or QR scans.
- MySQL or Postgres.

## Context and Contracts

- Migration 0144 splits `attendance.write`. It applies to every role, system or
  custom. A role holding `attendance.write` and `attendance.delete` gets qr,
  manual, import, edit and approve. A role holding `attendance.write` only gets
  qr and manual. Then `attendance.write` and its grants are deleted. Downgrade
  re-creates `attendance.write` for every role holding `attendance.manual`. It
  also sets VIEWER `is_default = 0` and adds `QR_CHECKIN`.
- Migration 0145 adds `user_centre_role.all_centres BOOLEAN NOT NULL DEFAULT 0`.
- Migration 0146 adds `sevadar_attendance.back_dated BOOLEAN NOT NULL DEFAULT 0`
  and the table `attendance_review_entry`: centre, sevadar, proposed times and
  business day, reason (up to 500 characters), days back, limit, the two trigger
  flags, daily count and cap, route (QUEUED or DIRECT), status (PENDING,
  APPROVED, REJECTED), requester, decider, decision note, resulting
  `attendance_id` (indexed) and `row_version`. It also seeds the four settings:
  the two numbers and the two on/off keys (both off). It is edited in place
  because it is not merged and has never run on a centre database.
- Built-in roles after the split: NATIONAL_ADMIN all; CENTRE_ADMIN read, qr,
  manual, import, edit, delete, approve, export; COORDINATOR read, qr, manual;
  VIEWER and NATIONAL_VIEWER read; QR_CHECKIN qr.
- Manual attendance route: refuses with an "approval needed" code. The detail
  carries only the code, a message and two flags, never the limits (Decision 041,
  14 Nov). A queue route stores the PENDING entry with the reason. Approve and
  reject routes decide it with a version check. Bulk approve takes up to 50.
- Approval re-runs the direct-save checks: sevadar still active, check-in rules
  pass, no overlap. A failed check leaves the entry PENDING and states the
  action, the reason and the fix.
- Settings card "Attendance approvals" edits the two numbers and the two "No
  limit" boxes. Only a national `role.manage` holder can change them. Each
  change is audited.
- Generated contract artefacts are regenerated in the same commits as the route
  changes.

## Ordered Packages

Commit hashes are from `git log b85370fb..HEAD` on the feature branch.

### Package 1 — permission split migration

- `8c708aa4` feat(auth): split attendance write permission.
- `9d2de90d` fix(auth): seed only new attendance codes.
- `55d9ac5c` fix(auth): freeze 0144 seed and bump on downgrade.
- Files: migration 0144, `role_enum.py`, `auth.py`, v1 role map.
- Verify: `test_attendance_permission_split_migration.py`, including upgrade,
  downgrade and a custom role.

### Package 2 — route gates and QR photo access

- `c4f9eed7` feat(attendance): gate routes by split permissions.
- `3242e40d` fix(attendance): tighten gates and QR photo access.
- `7b07314c` test(auth): pin handler-gated routes in sweep.
- Verify: `test_attendance_permission_gates.py`, including the QR-only route
  sweep and an end-to-end check-in and check-out at a centre given by an
  all-centres grant.

### Package 3 — no default role and QR-only shell

- `f95c10b5` feat(users): stop granting a default role.
- `9c09f125` feat(shell): QR-only shell and split gates.
- `26e9ddaf` fix(shell): wait for user before centre fetch.
- Verify: `test_users.py`; frontend `auth-gate-redirect.test.tsx` and
  `attendance-gates.test.ts`. A QR-only user opening `/` or `/sevadars` lands on
  `/check-in` and no centre or person request is sent.

### Package 4 — all-centres and multi-centre grants

- `8b8dd8c0` feat(auth): all-centres and multi-centre grants.
- `9f4a015f` fix(auth): honour all-centres grants everywhere.
- `a25433c7` feat(settings): give a role at many centres.
- `da31c6ee` fix(settings): reset centres on role change.
- `205aaee2` fix(settings): show server reason for skipped centres.
- Verify: `test_role_all_centres.py`; `role-assignment-dialog.test.tsx`.

### Package 5 — review queue rules and storage

- `22c749e4` feat(attendance): queue late and over-cap entries.
- `bf08b1dc` fix(attendance): corrections keep back-dated flag.
- `f06c099c` fix(attendance): index review entry attendance_id.
- Verify: `test_attendance_review_rules.py`, including the centre day boundary:
  an entry saved at 23:30 centre time (12:30 UTC) uses the centre's day for
  days back and the daily count.

### Package 6 — role centre editing

- `0560df7e` feat(auth): set a role's centres in one save.
- `5ab0443c` fix(auth): limit centre saves to revoke rules.
- `8d6053cf` fix(auth): keep hidden grants out of centre saves.
- `a8d73b04` feat(settings): edit a role's centres.
- `f5bd1e42` fix(settings): tidy role edit labels and reset.
- `d95ff10c` fix(settings): count all-to-centres switch as adds.
- Verify: `test_role_centres_set.py`; `role-assignment-dialog.test.tsx`.

### Package 7 — approve and reject

- `279ece0f` feat(attendance): approve or reject queued entries.
- `3baedd76` feat(attendance): add names to review entries.
- `8c49e3ab` fix(attendance): harden review approval messages.
- Verify: `test_attendance_review_approvals.py`, including approval after the
  sevadar became inactive or a real record now overlaps (refused, entry stays
  PENDING) and two approvers deciding the same entry (second gets 409, no second
  row).

### Package 8 — approval dialog, approvals page and settings card

- `ce8abfed` feat(attendance): approval dialog for entries.
- `7bf8b139` fix(attendance): lock dialog while sending.
- `40bc5a63` feat(attendance): approvals page and settings.
- `08598d9c` fix(attendance): approvals review fixes.
- Verify: frontend `approval-needed-dialog.test.tsx`, `approval-flow.test.tsx`,
  the approvals page test and the settings card test. "Attendance Approvals"
  at `/attendance/approvals` must not also light up "Sevadar Attendance".

### Package 9 — review fixes before QA

- `03797f0a` test(attendance): speed up selection cap test.
- `61c25544` fix(attendance): show approvals for all centres.
- `046edc71` fix(attendance): say 1 day back, not 1 days.
- `a78445d2` fix(attendance): keep review limits private.
- `8f9955c0` fix(attendance): generic approval dialog text.
- `74a80076` refactor(attendance): drop unused dialog detail.
- `c0d51325` fix(attendance): stack approvals on phones.
- `9eae0df2` fix(attendance): pin approval actions on phones.

### Package 10 — whole-branch review fixes

- `397f9db3` fix(attendance): polish approvals review details (names kept in
  bulk results, submitted date, plural and zero limit wording, settings page
  without permission, unused `useAssignRole` removed).
- `ec7a4a7b` fix(attendance): explain 0144 downgrade refusal.
- `3ff00bc8` refactor(attendance): split long approval functions (no behaviour
  change; `useRoleCentresEditor` extracted from the role dialog).

### Package 11 — limit switches and approver comments

- `672dd61f` feat(attendance): limit switches, approver notes.
- `88e83864` test(attendance): pin hidden note, switch defaults.
- `92286d4a` feat(attendance): no-limit boxes, approver notes.
- `a57bf77e` fix(attendance): split decision form, tap targets.
- `478c5fce` fix(attendance): reset share box on short note.
- docs(attendance): note queue edge cases.
- Verify: backend review rules and approvals tests (both limits off, hidden
  note, no review row for an approver's old save, 0146 downgrade); frontend
  settings card, approval form and sidebar tests.

## Concrete Steps

1. Write the red tests for each package before its code.
2. Packages 1 to 3: permissions, gates and the QR-only shell.
3. Packages 4 and 6: grants and the role dialog.
4. Packages 5 and 7: queue rules, storage, approve and reject.
5. Package 8: dialog, approvals page and settings card.
6. Full local gate, then independent QA and screenshots of every changed screen
   before the push.

## Validation

- Focused, from `apps/backend` with `.env.test`: `uv run --locked --env-file
  .env.test pytest` on `test_attendance_permission_split_migration.py`,
  `test_attendance_permission_gates.py`, `test_attendance_review_rules.py`,
  `test_attendance_review_approvals.py`, `test_role_all_centres.py`,
  `test_role_centres_set.py` and `test_users.py`. Expected all pass.
- QR-only route sweep: a QR-only user calls every registered API route. Only the
  QR routes, the photo route, `/users/me`, sign-out, password and MFA routes may
  succeed.
- Broader: `PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest -q`
  with zero failures; `ruff check .`, `ruff format --check .` and `mypy app`
  clean.
- Contract: `scripts/verify_api_contract.py` passes after `--write` and
  `npm run contract:generate`.
- Migration: `alembic upgrade head`, `downgrade -1` and `upgrade head` for 0144,
  0145 and 0146, clean on SQLite with `PRAGMA integrity_check` ok.
- Frontend, from `apps/frontend`: `npm run lint`, `npm run typecheck`,
  `npm test`, `npm run build`.
- Browser/visual: `/attendance`, `/attendance/approvals`, the settings card, the
  role dialog (create and edit) and `/check-in` as a QR-only user, at 1440px and
  768px.
- Independent QA: target SHA recorded at handoff; rerun the broader gate.

## Recovery

Each migration is separate, so each downgrades alone. 0146 drops the review
table, the column and the four settings. Downgrading 0144 re-creates
`attendance.write` for every role holding `attendance.manual`, so a role that was
narrowed keeps no more access than it had.

Pending review entries are never attendance rows. Rejecting or discarding one
loses no attendance data. Approve is guarded by a version check, so a repeat
call fails with 409 and writes nothing.

No feature flag. Ticking No limit for both limits turns the queue off without a
deployment.

Decision record: [Decision 041](../../decisions/041-attendance-permissions-and-review-queue.md)
records the authorisation change and the 14 Nov owner decision.

Pre-deploy check, before upgrading a centre to 0144: confirm no role has the
label key "qr check-in" or the name `QR_CHECKIN` (unique index
`uq_role_label_key`). Downgrading 0144 refuses
while any QR check-in assignment exists, revoked history rows included, so the
rollback for a centre is the pre-upgrade backup.

## Artefacts and Interfaces

- Migrations `0144_attendance_permission_split`, `0145_role_all_centres` and
  `0146_manual_attendance_review`.
- `app/services/attendance_review.py` and `app/services/attendance_write.py`.
- `packages/api-contracts/openapi.json` and `openapi-types.ts`.
- `apps/frontend/src/components/attendance/approval-needed-dialog.tsx`,
  `review-waiting.tsx`, `review-mine.tsx`.
- `apps/frontend/src/app/(app)/attendance/approvals/page.tsx` and
  `apps/frontend/src/app/(app)/settings/attendance-approvals/page.tsx`.
- `apps/frontend/src/components/settings/role-assignment-dialog.tsx`.

## After deployment

Each centre reviews its role grants in Settings. A national admin turns the manual
limits on in Settings > Attendance approvals where the centre wants them.

Backlog: redesign audit permissions for all centres.

## Final Evidence

Not started. To be completed at handoff with delivered behaviour, the exact
commands and results, QA disposition, residual risk, any skipped checks and
follow-up work.
