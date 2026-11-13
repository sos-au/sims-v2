# Decision 041: Attendance Permissions and Manual Entry Review Queue

Status: Accepted
Date: 2026-11-13 (amended 2026-11-14)
Owner: Lead developer
Approvers: System owner (approved 13 Nov 2026; amended 14 Nov 2026)
Supersedes in part: Decision 033 (permission gates for correct and manual record)
Related: Decision 033, ExecPlan 31

## Decision Requested

Split the single `attendance.write` permission so each attendance act is a separate
grant. Hold manual entries that are old or numerous for approval before they count.

Why now: an access review on 13 Nov 2026 found a shared gate account with a
full desk role, data-entry users who could record attendance for any past date, and a
default role given to every new user.

## Decision

### Permissions

1. `attendance.write` is removed and replaced by five permissions:
   `attendance.qr`, `attendance.manual`, `attendance.import`, `attendance.edit` and
   `attendance.approve`. `attendance.read`, `attendance.delete` and
   `attendance.export` do not change.
2. Default grants. A role that could record attendance gets `qr` and `manual`. A role
   that also held `attendance.delete` (the admin roles) also gets `import`, `edit` and
   `approve`. `attendance.delete` stays admin-only. Migration 0144 applies this to
   every role, system or custom.
3. The built-in `QR_CHECKIN` role holds `attendance.qr` only. A user whose only
   permission is `attendance.qr` sees only the check-in screen.
4. New users get no role. VIEWER is no longer the default role.
5. A role can be given at all centres, including centres added later, or at several
   centres in one save. Only built-in non-national roles can be given at all centres,
   and only by a user with national `role.assign`.

### Review queue

6. A manual entry goes to a review queue if it is more than N days back, or if it is
   the person's (N+1)th direct manual entry that day. A queued entry is held in the
   `attendance_review_entry` table. It is not a `sevadar_attendance` row, so no count,
   report, export or profile shows it until an approver approves it.
7. Holders of `attendance.approve` at the centre are never queued. Their back-dated
   entries save at once, marked `back_dated`, with an approved review record.
8. Edits, imports and QR scans never queue.
9. System settings, both integers 0 to 100, editable by a national `role.manage`
   holder:
   - `attendance.manual.max_days_back`, default 10.
   - `attendance.manual.max_entries_per_day`, default 10.

### Privacy of the limits (owner, 14 Nov 2026)

10. The internal limits are never shown to the person entering attendance:
    - The approval dialog uses generic copy and names no trigger or number.
    - The 409 refusal detail carries only a code, a message and two flags.
    - Views for the submitter ("Sent by me") return the limit fields as null.
    - `GET` of the review settings needs `attendance.approve` or national
      `role.manage`. A user with neither is told they cannot view the limits and
      the page does not request them.
    - Approvers still see why an entry was flagged: back-dated, over the daily
      limit, possible duplicate.

### Lead rulings (14 Nov 2026)

11. The approvals list covers every centre the approver can act on. The centre
    switcher does not filter it.
12. The Waiting table stays a table, as DESIGN.md requires ("tables stay
    tables"). On phones the Decision column is sticky.
13. `back_dated` records lateness at submission time. Approval does not
    recalculate it.

## Supersession

Decision 033 stays in force except for two permission gates:

- Correct: `attendance.write` becomes `attendance.edit`. By default this is
  admin-only.
- Manual record: `attendance.write` becomes `attendance.manual`.

The void and correct mechanics in Decision 033 do not change. Void stays on
`attendance.delete`.

## Consequences

- COORDINATOR and custom roles that held `attendance.write` lose correct and import unless they are
  given `attendance.edit` or `attendance.import`.
- A QR-only user can preview, check in and check out, and can load a current profile
  photo. The user cannot call other routes.
- Approval re-runs the direct-save checks. A failed check leaves the entry pending.
- Migration 0144 downgrade re-creates `attendance.write` for every role holding
  `attendance.manual`. It refuses while any QR check-in assignment exists, revoked
  history rows included, because the app cannot remove them. Restore the
  pre-upgrade backup instead.

## Rejected options

- A `back_dated` flag on `sevadar_attendance` only: rejected because pending rows
  would be counted by every query that reads that table.
- Reusing the import intake tables: rejected because they are built for matching
  unknown people.
