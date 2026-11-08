# Decision 040: Canonical Card ID and Card Lifecycle

Status: Accepted
Date: 2026-11-08
Owner: Lead developer
Approvers: Product, Centre Operations, Security, QA
Supersedes in part: Decisions 006, 020, 021
Related: Decisions 005, 015, 017, 018, 022, 027
Approval evidence: Owner approved the design on 2026-11-08.

## Decision Requested

Give every sevadar one permanent card ID when the profile is made, so nobody issues
it by hand. Keep one stored value for each fact about a card. Let operators print,
reprint, reset, revoke, reinstate and replace a card from the ID Cards screen and the
profile, with every action recorded in plain words.

Why now: the "Issue ID card" step is extra work that SIMS v1 did not have. After a
revoke, no path can make a new card (`Card code already exists`). The card ID is
spread over four places.

## Decision

The rules below replace the parts of Decisions 006, 020 and 021 that differ. Anything
those decisions say that is not changed here stays in force. In this record "SIMS v1"
means the previous Django system.

### Card ID

1. The backend makes the card ID when the profile is created, in every create path:
   `POST /sevadars`, full registration, pipeline records, demo fixtures and the v1
   import. Hosted guests (`guest_handoff`) are on hold and do not change. The "Issue ID
   card" button and `POST /id-cards` are removed.
2. Format:
   - v1 sevadars: state prefix plus the v1 sevadar number, with no padding
     (for example `36914`).
   - New sevadars: state prefix plus the sevadar reference number padded to six digits
     (for example `3014000`). v1 numbers have at most five digits, so the two series
     never overlap.
   - The prefix always comes from the state of the database centre. There is no `99`
     fallback. If the state is missing, creation fails with a clear error.
3. One field, `sevadar.card_id`, holds the card ID. It is unique and never changes.
   Every screen, export, report, search, Comms Management run, check-in and print reads
   it. v1 values are copied from `simsv1_card_id`, and then `simsv1_card_id` is
   dropped.
4. A card row keeps no copy of the card ID. `id_card.card_code` and the unique rule
   `uq_id_card_centre_code` are dropped. A card row links to its sevadar by the
   sevadar's internal ID, like every other table.
5. Card-number alias rows (`card_number` and `card_code_digest`) are deleted, and no
   code reads or writes them. Migration `0054` stays, because published migrations are
   a fixed chain.
6. The UUID is the record ID. The `SVD-…`, `SGT-…` and `FAM-…` numbers stay as
   human-readable aliases. Sevadar numbers are not consolidated.

### QR codes

7. The `qr_credential` table keeps one row per code. The column that holds the code
   (`token_digest`) is renamed `id_qr_code`. Each sevadar has one active code. Older
   rows are history, so "Undo QR reset" and the scan messages work.
8. v1 QR codes stay active and are printed as they are. The code changes only on a QR
   reset or "Issue new card". Known and accepted: a v1 code is base64 of
   `<v1 sevadar number>:<timestamp>`, and a reset replaces it with a random code.

### Card rows and statuses

9. A card row is one card ID with one QR code. Reprints with the same code stay on the
   same row. A QR reset or "Issue new card" closes the row and starts a new row with
   the same card ID and a new code.
10. Current statuses: Not printed, Printed, Given to sevadar. Closed statuses: Revoked;
    Card damaged and returned; Lost; Replaced (with the typed reason); Cancelled
    (closed by "Undo QR reset").
11. Rows that exist before this change:
    - Damaged (the QR code still works) stays the current card. A reprint adds a history
      line and sets it to Printed. A QR reset is also possible.
    - Returned (the QR code is already off) and Revoked offer only "Issue new card",
      because old records lack what "Reinstate" needs. The database changes touch no QR
      code.

### Printing

12. A reprint is: select rows on ID Cards and press PDF or Badgy. It uses the same row,
    the same card ID and the current QR code. Downloading alone is not counted as a
    print.
13. "Mark printed" (single and bulk) is allowed on Not printed, Printed, Given to
    sevadar and old Damaged rows. Status changes only from Not printed to Printed and
    from old Damaged to Printed. Each mark adds one history line with:
    - the format: taken from the card's latest unmarked download, or else a popup asks
      PDF, Badgy or Not known;
    - whether it is a first print or a reprint, and whether the QR code is the same or
      new;
    - for a reprint, a required reason: Damaged, or Other with a text box. When several
      rows are marked together, one reason is chosen once and applies to every reprint
      in the selection. First prints need no reason.
14. Only Active sevadars can be printed. The ID Cards screen shows only the cards of
    Active sevadars. This is fixed in code, and the screen has no sevadar-status
    filter.
15. The ID Cards screen has a card-status filter that accepts several choices and has
    no default. PDF and Badgy buttons sit at the top, each shown by its permission.
    "Clear selection" at the top clears rows on all pages. Selection works across pages
    and clears after a successful print and on a centre change. The placeholder-photo
    flow is restored on this screen. Only current rows can be selected for print.
    `/id-cards/print` is removed.

### QR reset, undo, revoke, reinstate, new card

16. QR reset needs `qr_credential.reset`. A popup asks why: "Card damaged and returned",
    "Card lost" or "Other" with a text box. The current row closes with that status, a
    new Not printed row starts with a new random code, and the old code shows the
    replaced message at scan. A reset is not offered while the current card is Revoked.
17. Undo QR reset needs the same permission and is allowed at any time. It turns the
    previous code back on, reopens the previous row with its earlier status, and closes
    the newer row as Cancelled. If the newer card is already Printed or Given to
    sevadar, a popup first warns: "The new card was already printed. If you undo, the
    new card will stop working at check-in, and the old card will work again." (or
    "already given to the sevadar"). The undo runs only if the operator confirms. A
    later reset always makes a brand-new code.
18. Revoke needs `id_cards.revoke` and a reason. The row closes as Revoked and its code
    is turned off. The profile shows a "Card revoked" flag with the reason, who and
    when, and two buttons: "Issue new card" and "Reinstate card".
19. Reinstate needs the same permission and works only while no newer row exists. The
    same code turns back on and the row returns to its earlier status.
20. "Issue new card" needs the same permission. It starts a new Not printed row with
    the same card ID and a new code.
21. Scan messages carry no personal data:
    - Revoked: "Card revoked. Please see the admin office for details."
    - Replaced by a reset, lost, damaged and returned, cancelled, or a v1 code that was
      replaced: "This card has been replaced and is no longer active. Please return it
      to the admin office."
    - Unknown code: unchanged.

### History on the profile

22. The ID and QR section lists every print, reprint, QR reset, undo, revoke, reinstate
    and new card, with the reason, who did it, and the date and time in the time zone
    of the database centre. It is written in plain words, with a summary such as
    "Printed 1 time. Reprinted 2 times. QR code reset 1 time." Imported v1 print events
    count like any other print, with no separate label or column. Their format is not
    recorded, so they read "Printed (format not known)". Statuses show in plain words.

### Permissions

| Code | Covers | Upgrade grant |
|---|---|---|
| `id_cards.print.pdf` (new) | Print ID cards as PDF | roles with `id_cards.write` |
| `id_cards.print.badgy` (new) | Print ID cards for Badgy | roles with `id_cards.write` |
| `id_cards.placeholder_photo.approve` | Print with a placeholder photo | unchanged |
| `qr_credential.reset` (new) | Reset a QR code; undo a reset | roles with `qr_credential.write` |
| `id_cards.revoke` | Revoke, reinstate, issue new card | unchanged |
| `id_cards.write` | Mark printed; record handover | unchanged |

23. Creating a sevadar needs `sevadar.write`. The code and card ID are part of
    creation, so `qr_credential.write` has no use and is deleted. Built-in roles keep
    their access, because both hold `sevadar.write`. The migration logs any custom role
    that held `qr_credential.write` without `sevadar.write`. `qr_credential.reset`
    replaces `qr_credential.write` in `PRIVILEGED_PERMISSIONS`. New codes are added to
    the role matrix explicitly, and the migration updates changed descriptions.
24. The unused route `POST /qr-credentials/{sevadar_id}/revoke` and its test are
    deleted, so the Revoke button is the only way to revoke.

### Existing data

25. Group A (v2 sevadars with no card and no v1 card ID) keeps an empty `card_id` after
    the upgrade. They are fixed later, locally in the Melbourne database, outside any
    commit or repository file, as a separate task. The lead asks the owner before
    touching that database. The Melbourne data fix is applied before this change is
    deployed there. Melbourne's `simsv1_card_id` values are correct.
26. A v1 sevadar always takes `simsv1_card_id`. If an existing card row holds a
    different code (for example a v1 number without the state prefix, which the old
    card-number alias produced), the v1 value still wins and the upgrade log lists the
    difference. A `99` prefix or a duplicate is left empty and listed. The log may name
    the sevadar, with the internal ID and sevadar number, and holds no QR code.
27. Every sevadar with a `card_id` and no card row gets a Not printed card row. A
    never-printed card does not block or complicate person deletion.

### Non-goals

Moving a sevadar's card on centre change; hosted guests; the Melbourne data fix; the
Decision 027 request workflow; kiosk hardware.

## Alternatives Rejected

- Keep a card code on every card row: rejected. It is a second copy of one value and
  it clashes with the unique rule when a revoked card needs a new row.
- Calculate the card ID at print time: rejected. Operators need the ID before the
  first print, and a calculated value can differ between screens.
- Keep card-number alias rows: rejected. They duplicate `card_id` and produced
  different codes for the same sevadar.
- Make a new QR code on the first v2 print of a v1 card: rejected. Cards already in
  hand would stop working for no gain. A reset or "Issue new card" replaces the code
  when needed.

## Consequences

- One value to search, export and audit. Reports that read `simsv1_card_id` or the
  card row move to `sevadar.card_id`.
- Operators lose the "Issue ID card" step and gain reset, undo, revoke, reinstate and
  new card with a plain history.
- A v1 code is guessable from the sevadar number until a reset replaces it. This risk
  is accepted by the owner (ruling 8).
- Group A sevadars have no card ID until the separate local fix.

## Migration Impact

Migration `0141_canonical_card_id` (one revision, after `0140_comms_management`):

1. Add `sevadar.card_id` (string, unique, empty allowed for group A).
2. Fill it from `simsv1_card_id`, else from the sevadar's existing card row. Skip and
   log the cases in rulings 25 and 26.
3. Create Not printed card rows (ruling 27) with source MIGRATION and the system as
   actor.
4. Drop `id_card.card_code` and `uq_id_card_centre_code`, and drop
   `sevadar.simsv1_card_id`.
5. Delete card-number alias rows.
6. Rename `qr_credential.token_digest` to `id_qr_code`, with its unique constraint.
7. Add the print-event columns (format, same or new QR code, reprint reason) and the
   new status and event values as plain strings.
8. Seed the new permissions, copy role grants and update descriptions.

Downgrade restores structure and the values it can: `simsv1_card_id` for v1 rows and
`id_card.card_code` from `card_id`. Deleted alias rows are not restored. The previous
version still works without them, because it falls back to calculating the card ID.

## Open Risks

- Group A sevadars stay without a card ID until the Melbourne local fix.
- Custom roles that held `qr_credential.write` without `sevadar.write` lose that
  access. The migration logs them so an administrator can review.
- Print format is known only when a download precedes the mark. Otherwise the
  operator chooses, and "Not known" is allowed.

## Acceptance Evidence

- Permissions: `test_card_permissions.py` (new codes, role grants, `sevadar.write` is
  enough to create a sevadar, PDF, Badgy and reset routes each need their own code).
- Card ID: `test_card_ids.py` (v1 and new formats, prefix from the database centre,
  no `99` fallback, every create path, concurrent clash returns 409).
- Migration: `test_card_id_migration.py` (fill order, v1 value wins, duplicates and `99`
  left empty and logged, downgrade values, alias rows deleted).
- Card rows: `test_initial_card.py` (a Not printed row with every profile, issue route
  gone, deletion not blocked).
- QR column and v1 codes: `test_qr_credentials.py`, `test_qr_credential_migration.py`
  and `test_id_card_paper_print.py` (column is `id_qr_code`; a v1 code prints
  unchanged; a reprint reuses the code).
- Printing: `test_card_print_marking.py` (format, reasons, bulk rules, closed rows
  refused, filters).
- Reset and undo: `test_card_qr_reset.py` (reasons, closed statuses, undo with
  confirmation, a second undo refused).
- Revoke, reinstate, new card: `test_card_revoke_lifecycle.py`.
- Scan messages: `test_qr_credentials.py` and `test_qr_check_out.py` (exact copy, no
  personal data, unresolvable centre gives a plain 404).
- History: `test_card_history.py` (counts, order, actor, imported v1 events).
- Docs validator, API contract check, frontend lint, format, typecheck and component
  tests, and the browser harness pass on the final branch.

## Amendment Log

| Date | Change | Source |
|---|---|---|
| 2026-11-08 | Accepted. Supersedes in part Decisions 006 (v1 QR codes on new prints), 020 (identifier source labels and card-number aliases) and 021 (card statuses and replacement). | Owner approval on 2026-11-08. |
