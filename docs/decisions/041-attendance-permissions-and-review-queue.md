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
9. System settings, editable by a national `role.manage`
   holder:
   - `attendance.manual.max_days_back` and `attendance.manual.max_entries_per_day`,
     integers 0 to 100, default 10 each.
   - `attendance.manual.max_days_back_enabled` and
     `attendance.manual.max_entries_per_day_enabled`, 0 or 1, default 0. A missing
     row means off.

See "Limit switches and approver comments" below for how the switches change
rules 6, 7 and 9.

### Privacy of the limits (owner, 14 Nov 2026)

10. The internal limits are never shown to the person entering attendance:
    - The approval dialog uses generic copy and names no trigger or number.
    - The 409 refusal detail carries only a code, a message and two flags.
    - Views for the submitter ("Sent by me") return the limit fields as null.
    - `GET` of the review settings needs `attendance.approve` or
      `role.manage`. Only a national `role.manage` holder can change the
      settings. A user with neither permission is told they cannot view the
      limits and the page does not request them.
    - Approvers still see why an entry was flagged: back-dated, over the daily
      limit, possible duplicate.

### Lead rulings (14 Nov 2026)

11. The approvals list covers every centre the approver can act on. The centre
    switcher does not filter it.
12. The Waiting table stays a table, as DESIGN.md requires ("tables stay
    tables"). On phones the Decision column is sticky.
13. `back_dated` records lateness at submission time. Approval does not
    recalculate it.

### Limit switches and approver comments (owner, 14 Nov 2026)

14. Each limit has its own "No limit" box. Ticked: the limit is off, and the
    number is greyed out and kept. Unticked: the kept number applies again. A
    greyed number that is empty or invalid does not block the save. The page
    sends the last valid stored number.
15. After the upgrade both limits are off, with the numbers at 10 and 10. A
    national admin turns them on in Settings > Attendance approvals.
16. When the day limit is off, no entry counts as back-dated. `back_dated` is
    false, and an approver's own old save writes no DIRECT review row. When the
    daily limit is off, no entry is over the daily limit. While both limits are
    off, manual records never wait for approval. Entries already waiting stay
    waiting, and approvers can still approve or reject them.
17. `GET /attendance/review-entries/count` returns `waiting` and `queue_on`.
    `queue_on` is true when either limit is on. It shows no numbers, so the
    limits stay private.
18. While both limits are off, "Attendance Approvals" shows in the menu only to
    holders of `attendance.approve`. A person who can only add manual attendance
    does not see the menu item, even if entries they sent are still waiting. The
    approvers can still decide those entries. The person sees the result in Sent
    by me when a limit is on again.
19. Approve takes an optional comment. Reject keeps its required comment, 5 to
    500 characters. A comment of 1 to 4 characters on approve is refused with
    "Write at least 5 characters, or clear the comment." Both forms have the box
    "Show this comment to the person who sent it", unticked by default.
    `share_note: true` with no comment returns 422.
20. A comment that is not shared does not show in the sender's "Sent by me"
    (`decision_note` is null unless `decision_note_shared` is true), and the same
    holds for the manual-entry route that returns the submitter view. The comment
    stays on the entry and in the activity log. Holders of `audit.read` can read an
    unshared comment in the activity log. The audit permissions redesign on the
    backlog covers this. Approvers have no list of decided
    entries, so they do not see it again.
21. "Approve selected" (bulk) takes no comment.
22. If a rejected entry has no shared comment, the sender sees "Rejected" and
    the line "Ask an approver if you need the reason."
23. Committed docs, commit messages and pull requests hold no centre-specific
    data: no account usernames, no custom-role names from a centre, no
    "<centre> review" framing and no notes about a centre's database copy.

## Supersession

Decision 033 stays in force except for two permission gates:

- Correct: `attendance.write` becomes `attendance.edit`. By default this is
  admin-only.
- Manual record: `attendance.write` becomes `attendance.manual`.

The void and correct mechanics in Decision 033 do not change. Void stays on
`attendance.delete`.

## Consequences

- COORDINATOR and custom roles that held `attendance.write` lose correct and import
  unless they are given `attendance.edit` or `attendance.import`.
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

## Note 2026-12-23: Temporary profile permissions

Migration 0170 removes `attendance.import`. After the attendance import moved to
its own `attendance_import.*` permissions, the code gated only temporary profiles.
Temporary profiles use `temporary_profile.read`, `temporary_profile.write` and
`temporary_profile.manual`. See the 2026-12-23 note in Decision 022. The text
above stays as the November record.

## Note 2027-01-01: "Backdated" and "Modified" labels

The owner separated the attendance row label from the review queue. Item 16
does not apply to the row label. Lead ruling 13 still holds: the value is set
when the entry is sent, and approval does not recalculate it.

- `sevadar_attendance.back_dated` (the "Backdated" label on the profile) is
  true for every manual entry whose business day is before the centre's day
  on which it was saved, whatever the settings. For an entry approved from the
  queue, the day it was sent counts, not the approval day.
- The day limit and the daily limit only decide what goes to the queue. The
  409 detail, the review entry's `back_dated` and the approver's DIRECT record
  still follow the day limit.
- A correction keeps the label of the row it replaces. A row that replaces
  another row shows "Modified" (the record's `modified` field).
- Migration 0172 sets the label on saved manual rows by the same rule. A
  correction whose first row is missing keeps its stored value.
- The word is "Backdated", one word, as in the Oxford dictionary (owner,
  2 Jan 2027). Code names such as `back_dated` do not change.

The text above stays as the November record.
