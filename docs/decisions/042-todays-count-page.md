# Decision 042: Today's Count Page

Status: Accepted
Date: 2026-12-24
Owner: Lead developer
Approvers: System owner (approved 24 Dec 2026)
Related: Decision 015, Decision 041

## Decision Requested

Give each centre a count of today's attendance that anyone on site can open
without signing in, on a laptop or a phone. Give permitted users a breakdown of
the same day by time slot.

## Decision

### Page and address

1. The page is `/todays_count`, outside the app shell, like the `/kiosk` pages. The
   page and `GET /api/v1/todays-count` are always open. They need no sign-in, no
   setting and no permission.
2. The page shows two numbers:
   - "On site now": distinct sevadars with an open session today.
   - "Checked in today": distinct sevadars with a check-in since midnight in the
     database centre's time zone.

   The page reads only the sevadar attendance table. Temporary profiles count
   there once the temporary profile redesign records their check-ins in it, linked
   to a person or not; the page never reads the old temporary tables. Voided and
   superseded rows do not count. The numbers cover today only. The figures count
   every attendance row of the day with no centre filter, because each database
   serves one centre.

3. The page refreshes every 60 seconds. A failed refresh keeps the last numbers and
   shows when they were last updated. When the database centre is not set, the
   address returns 409 and the page tells the reader to ask the system
   administrator.

### Breakdown

4. One new permission, `todays_count.breakdown` ("View today's count breakdown"),
   is checked at the database centre. Migration 0171 gives it to the built-in
   National admin and Centre admin roles only. Other users get it through a custom
   role.
5. Holders see a 30-minute or 1-hour switch, a chart (check-ins in each slot as
   columns, people on site as a line) and a table with the columns Slot, Check-ins,
   Check-outs, Currently on site and Checked in so far. The current slot is marked
   "so far". `GET /api/v1/todays-count/breakdown` returns 401 without a session and
   403 without the permission.
6. The breakdown reply carries the two numbers too. A holder's page makes only this
   request, so the figures and the table always come from one reply. When a
   refresh gets 401 or 403, the page removes the breakdown and goes back to the
   open address for the figures.
7. A check-out with a time earlier than its own check-in counts in the check-in's
   slot. On the day the clocks go back, a slot time that happens twice carries the
   zone short name, for example "02:00 am–02:30 am AEDT" and
   "02:00 am–02:30 am AEST".
8. The menu item "Today's count" (Attendance) shows only to holders at the database
   centre. A user whose only workspace is the breakdown lands on the page. Every
   signed-in user sees "Back to SIMS".

### Network reach

9. SIMS servers are LAN-only (Decision 015). The centre's network decides who can
   open the page: the infra and security team's Wi-Fi access policy controls
   whether a guest device reaches the LAN. The app adds no control of its own.

## Consequences

- Anyone on the centre network can see the two numbers. The open address returns
  counts and a time only; it returns no names or identifiers.
- No setting can close the page. Closing it needs a new decision.
- The breakdown permission follows the usual role rules (Decision 041): a custom
  role can carry it at one centre.

## Rejected options

- A switch "Show today's count without sign-in". The owner rejected it on 24 Dec
  2026: the numbers are aggregates, teams on site need them all day, and other
  centres have the same use.
- A `todays_count.read` permission for the two numbers. It protects nothing once
  the numbers are always open.
- A net change column. The on-site line shows the same change.
