# Decision 026: Recurring Contact Audience Exports

Status: Accepted
Date: 2026-08-01
Amended: 2026-10-31 (owner rules from the Melbourne pool trial run; see Amendment Log)
Owner: Lead developer
Approvers: Centre Communications, Seva Management, Product, Privacy, Security, QA
Related: Decisions 012, 013, 017, 018, 022 and 025
Approval evidence: Owner accepted the 2026-10-31 amendment as final on 2026-10-31. It
supersedes the 2026-08-01 draft. Other listed approvers have not reviewed it.

## Decision Requested

Replace monthly spreadsheet manipulation for WhatsApp community maintenance with a
first-class, parameter-driven contact audience workspace named **Comms Management**
in the UI. SIMS produces a privacy-reduced Google Contacts CSV, stable pseudonymous
`*N` labels, an operator summary of group changes and an explainable delta against
the last applied list. SIMS does not send WhatsApp messages or claim delivery
confirmation.

## Current Process and Problem

Centre operators keep a WhatsApp community for Property pool-team sevadars. It
replaced a broadcast list after WhatsApp restricted broadcast-list use on the centre
number. The community has groups of 50, so each member sees at most 49 other numbers.
Pool membership exceeds 1,000 people and includes many infrequent attendees.

Each month an operator exports pool sevadars and attendance from SIMS and keeps
sevadars with at least one counted attendance in the last 18 months. Sunday
attendance does not count. A Wednesday check-in from 6 pm does not count for a
sevadar who also holds a seva outside Property. The operator then sorts by sevadar
card ID, removes opt-out numbers and interstate sevadars, adds a committee/admin
list, keeps one row per mobile, labels each number `*1`, `*2` and so on, exports a
Google Contacts CSV, replaces the contacts on the community phone and changes the
WhatsApp groups by hand.

Too many group additions and removals caused WhatsApp to restrict the centre number.
Operators therefore keep each retained number at last month's label and give freed
labels to new numbers. This process is slow, hard to repeat and easy to misapply.
Current SIMS has no audience parameters, phone normalisation, stable label, run or
delta model.

## Decision

### Audience parameters

Each centre configures a versioned audience. Permitted operators edit every
parameter in the UI; no rule value is hardcoded:

- purpose and label, such as `PROPERTY_POOL_ACTIVE`;
- centre and as-of date (default: today in the centre timezone);
- selected category (default `Property`) and selected team (default `Pool`);
- membership mode:
  - `ANY_SELECTED`: at least one active selected-team seva; any other seva allowed;
  - `ONLY_SELECTED`: at least one active selected-team seva and no active seva in any
    other team;
  - `SELECTED_AND_OTHER`: at least one active selected-team seva and at least one
    active seva in another team;
  - `ONLY_SELECTED_IN_CATEGORY`: at least one active selected-team seva and no other
    active seva inside the selected category; seva outside the category is allowed.
    The pool audience uses this mode.
- sevadar status filter (default `Active` only) and member status filter (default
  `ACTIVE` only, which removes `OPTOUT`, `MOVED_INTERSTATE`, `LEFT_COUNTRY`,
  `UNREACHABLE_BY_PHONE` and `INACTIVE`);
- member centre must equal the audience centre (interstate removal); members of a
  satellite of the audience centre do not count;
- optional attendance criterion: threshold in distinct days (default at least 1),
  window in months back from the as-of date (default 18) and day/time exclusions
  (below);
- exclusion list and inclusion list (below);
- group size (default 50);
- output adapter and version.

An audience update changes only the parameters it sends. Every omitted parameter
keeps its stored value, and the merged parameters pass the same checks as a new
audience.

Team membership uses seva status `ACTIVE` on the as-of date: not deleted, event
active, and event dates covering the as-of date. `CLOSED` rows never count. Ended
seva use `CLOSED` only. An `ACTIVE` row with an end date and any `INACTIVE` row are
data-entry errors to correct at source; SIMS reports them for correction and does
not reinterpret them. Membership never uses rotation proposals or frontend state.

### Attendance criterion and day/time exclusions

- Count distinct days per sevadar from the window start to the as-of date. A day is
  the attendance date in the centre timezone, weekends included. Several check-ins on
  one day count once. Deleted, voided and superseded rows never count. Check-in times
  are stored in UTC and evaluated in the centre timezone (Decision 013).
- An attendance row without a check-in time is a data error. It is not counted, and
  SIMS lists it for correction.
- Each weekday may carry one exclusion rule:
  - `FULL_DAY`: no attendance on that day counts;
  - `FROM_TIME`: a check-in at or after the given local time does not count. A
    check-in before that time counts, even when the sevadar stayed later.
- Each rule applies to `ALL` sevadars or only to `OTHER_SEVA_HOLDERS`: sevadars who
  hold, on the as-of date, an active seva outside the selected category.
- Seva areas listed as ignored for the other-seva check do not make a sevadar an
  other-seva holder. Default ignored area: `Attendance Register`.
- Defaults: Sunday `FULL_DAY` for `ALL`; Wednesday `FROM_TIME` 18:00 for
  `OTHER_SEVA_HOLDERS`.
- A sevadar qualifies when the count of distinct days meets the threshold.

### Exclusion and inclusion lists

- Both lists are centre-scoped and persistent across runs. Each entry targets either
  a phone number or a sevadar record, and stores reason, added by and added at.
  Changes are audited.
- A number exclusion removes every candidate with that number (opt-outs). A sevadar
  exclusion removes only that record (test records, whose number may belong to a
  real sevadar).
- Inclusion entries (committee, admin and test recipients) are always added. They
  bypass every other rule: team, attendance, sevadar status, member status, member
  centre and the exclusion list.
- A sevadar inclusion whose mobile is missing, invalid, landline or dummy cannot be
  exported. It goes under "Action needed".
- The same target cannot be on both lists.
- A sevadar entry on either list needs the editor to hold `sevadar.read` at the
  target sevadar's member centre. An inclusion bypasses the selection rules, not data
  access. An unknown sevadar and one the editor cannot read get the same error.
- A list entry number must be a valid Australian mobile or an international number.
  Landline, dummy and invalid numbers are rejected.
- Real numbers live in protected centre data, never in code, Git or fixtures.

### Phone selection and deduplication

- Source member contact keeps the raw value. Export uses a normalised E.164 value.
  Australian forms (`04…`, `4…` without the leading zero, `+61…`, `61…`, `0061…`)
  normalise to `+614…`. A number with an explicit `+` country code other than `+61`
  is international. A number with no country code that is not an Australian form is
  invalid; SIMS never guesses a country.
- Missing, invalid, Australian landline (`+612`, `+613`, `+617`, `+618`) and dummy
  mobile numbers (`04` followed by one repeated digit, such as `0400 000 000` or
  `0411 111 111`) are not exported. They appear under "Action needed" by card ID.
- Candidates sort by the number part of the card ID, ascending (current card, else
  SIMS v1 card). Sevadars with no card sort last, oldest record first. Inclusion
  entries sort with the rest by card ID.
- One output row represents one number. The first candidate in sort order owns a
  shared number. When a later candidate's mobile is already owned and their
  alternate phone is an international number that is not owned or excluded, the
  alternate number is used.

### Stable privacy labels

- The phone-facing name is `*N` with no zero padding. Real names, member IDs, team,
  attendance and qualification reason are absent from the Google Contacts CSV.
- A label position belongs to a number within centre and audience. A number on the
  last applied list keeps its position. Positions freed by numbers that no longer
  qualify are reused: new numbers fill freed positions lowest first, in sort order,
  and remaining new numbers follow the highest position.
- A changed phone is a removal of the old number and an addition of the new number,
  because WhatsApp membership is per number.
- Group of position `N` is `ceil(N / group size)`; default size 50.
- Reusing freed positions keeps groups full while each change stays one removal or
  one addition in one group.
- A pseudonym reduces casual disclosure on the phone but is not anonymisation. The
  label/phone export remains protected personal data with bounded retention and
  access audit.

### Runs, baseline and delta

Run states:

```text
GENERATED -> APPLIED -> SUPERSEDED
GENERATED -> DISCARDED
```

- A run freezes parameters, list revisions, as-of date, source counts and a result
  hash.
- The comparison baseline is the last `APPLIED` run. The operator marks a run
  `APPLIED` after the phone contacts and WhatsApp groups are updated. A generated run
  that is never applied does not move the baseline.
- First run: the operator uploads the current Google Contacts CSV. SIMS validates
  each `*N` label and number and records it as the first applied baseline, with
  source `IMPORT`. No identity is inferred from the import.
- Delta per group lists `ADDED` (position and number) and `REMOVED` (previous position
  and number) and counts `UNCHANGED`. Duplicate numbers in the baseline are reported.
- Applied runs are immutable. Corrections need a new run. A parameter change shows
  the delta size before generation; no full refresh is needed because positions
  belong to numbers.

### Outputs

One run can generate two separately authorised outputs:

1. **Phone operator package:** Google Contacts CSV with `*N` label and one E.164 phone
   field, plus an operator summary. The summary lists "Action needed" items first
   (missing, invalid, landline and dummy numbers by card ID), then import steps,
   totals and per-group removals (plain numbers) and additions (`*N` and number). No
   real name, attendance, team or reason.
2. **Restricted reconciliation report:** card IDs, real names, statuses, counted
   attendance, number handling and the reason for every candidate's outcome. Never
   supplied to a phone-only operator by default.

Google Contacts headers, UTF-8 encoding, phone type/value fields and empty-value
behaviour come from a versioned approved golden sample. CSV formula-leading cells
are field-specific: the phone value is server-generated trusted E.164 matching
`^\+[1-9][0-9]{1,14}$` and kept unchanged for Google import; the label matches
strict `^\*[0-9]+$`. The phone package permits no untrusted free text. The
restricted report neutralises every untrusted formula-leading string. Exact-byte
SHA-256, row count, adapter version and expiry are recorded.

## Primary Operator Journey

1. Open **Comms Management** and select the saved audience.
2. Review parameters, day/time exclusions, exclusion and inclusion lists and the last
   applied baseline.
3. Generate a run. SIMS evaluates the full cohort, including zero-attendance people.
4. Review "Action needed", totals and per-group changes.
5. Download the phone operator package. Import the Google Contacts CSV and change the
   WhatsApp groups using the summary.
6. Mark the run `APPLIED`. It becomes next month's baseline.

## Security, Privacy and Reliability

- New centre-scoped permissions: `comms.read` (view audiences and runs),
  `comms.write` (edit parameters and lists, generate, apply, discard),
  `comms.export` (phone operator package) and `comms.reconciliation.export`
  (restricted report). The restricted report cannot be inferred from the phone
  package permission.
- Initial grant: centre admin and coordinator roles. The owner adjusts role grants
  after release. Role name alone grants nothing.
- Generation, list changes, apply, discard and downloads are audited without raw
  phones in logs.
- Each audience preview is access-audited. The audit row holds counts only (numbers
  and "Action needed" entries), never names or numbers.
- Row, byte and run-time limits are explicit before approval. More than 1,000 pool
  members must work without unbounded in-memory generation.
- Outputs are `TRANSIENT`, encrypted where persisted, short-lived, checksum-bound,
  legal-hold aware and deleted under approved TTL. Download links expire.
- Screens may show names and numbers to users with `comms.read`. Only the Google
  Contacts CSV must hold no name or ID.
- Direct WhatsApp/Google APIs, contact sync and delivery tracking are out of initial
  scope. Import remains operator-controlled.

## Alternatives Rejected

- Export names and phones directly: rejected; exposes unnecessary identity to the
  phone operator and loses the stable device workflow.
- Deduplicate by raw string: rejected; `04...` and `+61...` can be the same number
  while international forms need country-aware parsing.
- Renumber labels by row number each month: rejected; removals shift every later
  label and trigger mass WhatsApp changes.
- Never reuse a freed label (2026-08-01 text): replaced on 2026-10-31; groups thin out
  and new groups grow, with no fewer WhatsApp changes.
- Anchor labels to the person and emit `PHONE_CHANGED` (2026-08-01 text): replaced on
  2026-10-31; WhatsApp membership is per number, so a changed phone is always one
  removal and one addition.
- Include unknown or ambiguous numbers automatically: rejected; risks wrong-country or
  unintended household messaging.
- Make last month's CSV authoritative: rejected; parameters and source records live
  in SIMS. The imported CSV seeds the first baseline only.
- Automate WhatsApp updates: rejected for initial scope; no approved provider/API,
  delivery semantics or phone-device control exists.

## Migration and Open Approval Questions

- Seed the first baseline from the current Google Contacts CSV (`*N` and number).
- Approve the exact Google Contacts golden sample. The current template header
  contains the literal text `<number>` and an en dash (`Phone <number> – value`);
  Google's own export uses `Phone 1 - Value`.
- Decide whether member `contact_preference` affects selection.
- Correct source data: `ACTIVE` seva with an end date and `INACTIVE` seva.
- Approve maximum audience, run and output size, delta alert thresholds and TTL.

## Acceptance Evidence

- `ANY_SELECTED`, `ONLY_SELECTED`, `SELECTED_AND_OTHER` and
  `ONLY_SELECTED_IN_CATEGORY` return expected subjects from multi-team assignments;
  `CLOSED` rows never count.
- Attendance over the window includes the zero-attendance cohort and handles the
  exact threshold, voided and superseded rows and the centre timezone. Several
  check-ins on one day count once. An attendance row without a check-in time is not
  counted and is listed for correction. A Wednesday check-in at 17:59 counts and at
  18:00 does not for an other-seva holder; an ignored area does not make a sevadar an
  other-seva holder; Sunday never counts.
- Australian and international numbers export correctly; a shared number appears
  once and belongs to the first candidate by card ID; the international alternate
  replaces a duplicate mobile; missing, invalid, landline and dummy numbers are not
  exported and appear under "Action needed".
- A number exclusion removes every holder; a sevadar exclusion removes only that
  record; an inclusion entry is always added and bypasses team, attendance, status,
  centre and exclusion rules. A sevadar inclusion with a missing, invalid, landline or
  dummy mobile appears under "Action needed". The same target cannot be on both
  lists. A list number that is a landline, dummy or invalid is rejected.
- A retained number keeps its position; freed positions are refilled lowest first;
  extra numbers follow the highest position; groups follow the configured size.
- Only an `APPLIED` run moves the baseline; the CSV import seeds the first baseline.
- The phone package contains no real name, member ID, team or attendance data.
- Concurrent apply, replay and oversized run fail without a partial baseline or
  output.
- Formula, scope, permission, audit, checksum, expiry and cleanup tests pass.
- Google import preserves validated leading `+` E.164 values; malicious or untrusted
  restricted-report cells are neutralised without changing the phone package format.

## Amendment Log

| Date | Change | Source |
|---|---|---|
| 2026-10-31 | Number-anchored `*N` positions with freed-position reuse; `ONLY_SELECTED_IN_CATEGORY` mode; status-`ACTIVE` membership; configurable threshold, window, day/time exclusions, ignored areas and group size; landline and dummy removal; persistent exclusion/inclusion lists by number or sevadar; `GENERATED`/`APPLIED` runs with CSV-seeded baseline; `comms.*` permissions; UI name Comms Management. | Owner, after the Melbourne pool trial run on a 2026-10-26 data snapshot. |
| 2026-10-31 | Inclusion entries are always added and bypass every other rule (team, attendance, statuses, member centre, exclusion list); a sevadar inclusion with a missing or invalid mobile goes under "Action needed"; the same target cannot be on both lists. Attendance counts distinct days (count-unit question closed); a row without a check-in time is a data error. List entry numbers must be valid Australian mobiles or international numbers. Screens may show names and numbers to `comms.read` users; only the Google Contacts CSV holds no name or ID. The checked-in data-file security note and open question are dropped as outside this feature. | Owner, after reviewing the Package 1 plan. |
| 2026-10-31 | A sevadar entry on either list needs `sevadar.read` at the target's member centre; an inclusion bypasses selection rules, not data access. An audience update keeps every omitted parameter and checks the merged result. Each preview is access-audited with counts only. An included sevadar's unusable mobile reads "missing, invalid, landline or dummy", matching the phone rules. | Lead rulings on the final review of the Package 1 branch. |
| 2026-10-31 | Member centre counts the audience centre only; members of its satellite centres are removed. The owner confirmed that a sevadar entry on either list needs `sevadar.read` at the target's member centre. | Owner, after the Package 1 final review. |
