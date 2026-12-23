# Decision 022: Attendance Intake Reconciliation and Temporary Cards

Status: Approved
Date: 2026-07-27
Owner: Lead developer
Approvers: Attendance Operations, Product, Privacy, Security, QA
Approval evidence: User approved Decision 022 on 2026-08-01; temporary-subject and reconciliation defaults remain in force pending implementation evidence.
Related: Decisions 005, 016, 020 and 024

## Decision Requested

Retire separate intake app role. Keep historical submissions. Store raw submissions + every matching decision in SIMS. Temporary gate cards = provisional attendance credentials, not silently faked permanent identities.

## Problem

Intake form take free-text first name, last name, mobile, email. Import use first name + mobile as lookup key. Typos, family-shared mobiles, nicknames, messy formatting make unmatched rows → error CSV → fixed outside SIMS → reimported. Lose workflow history. Unresolved work hard to own.

V1 card printing separate defect: PDF generation auto-marks rows printed, hides them from next selection, makes printer-error recovery manual per-row reversal. Temporary-card support must not inherit either workflow.

## Product-Reported Pilot Evidence

Product owner reports a Melbourne pilot operating for about ten days as of
2026-08-01. Current SIMS v1 workaround creates permanent-looking profiles with dummy
name/mobile values and uploads "Temp Card Only" artwork so card template can render.
Operators report this is cumbersome. Repository has no immutable pilot counts,
defect log or sign-off yet; report is requirement evidence, not implementation proof.

Target must remove dummy data rather than automate it. Unknown name/mobile/email/photo
stay unknown on temporary subject. Temporary artwork is a versioned card template
asset, never profile data.

## Proposed Source-of-Truth Model

- `attendance_import_batch`: source system, source file/hash, centre, import
  intent, row-scope validation result, submitted/validated/published times, actor,
  counts, status. Mixed-centre files rejected unless row-level scope + authorised review explicit.
- `attendance_intake_record`: immutable raw first name, last name, mobile, email,
  source issuer/namespace, stable source row/reference, source revision,
  superseded-row link, raw payload reference, normalised search values, content
  hash, validation warnings, current reconciliation state.
- `attendance_match_candidate`: intake record, candidate subject, score, ranked
  signals, algorithm/version, generated time, candidate state.
- `attendance_reconciliation_decision`: intake record, selected target or explicit
  `NOT_A_MATCH`/`NEEDS_INFORMATION`, optimistic record version, decision key,
  actor, reason, previous decision, time, evidence snapshot. Concurrent conflicting decisions fail visibly, need review.
- `temporary_attendance_subject`: minimum provisional identity, source references,
  assurance state, centre, lifecycle, optional eventual member/sevadar link.
- `temporary_card_assignment`: issuer-scoped temporary card code, subject,
  assignment window, opaque high-entropy check-in reference, issue/return/revoke
  state, event history.
- `attendance_subject_link`: explicit permanent-sevadar or temporary-subject link
  per attendance event, with link state, source decision, correction
  history. Attendance must not rely on nullable identity with no subject kind.

Raw values kept for evidence, role-restricted. Normalised values = search aids, never replace source values.

CSV attendance staging keeps the supplied ID, names, phone, centre, check-in,
check-out, email, vaccination, visitor, company and declaration columns. Attendance
matching uses first name, last name, phone and optional email. Attendance publication
uses check-in and check-out times. Other CSV columns remain source evidence and do
not affect attendance recording. Check-out is nullable when source data has no
checkout timestamp or column.

Import cap: 10,000 rows, 25 MiB and 10 minutes per batch. Reject oversize before
staging. Persist chunks max 250 rows/2 MiB/60 seconds; parser memory max 256 MiB,
archive entries max 10,000, with durable progress.

## Matching Rules

1. Check-in authorisation resolves temporary code only against active assignment with
   issuer/centre/event/window/checksum. Historical reconciliation may resolve closed
   returned/revoked/expired assignment as-of source/event time; never authorises
   check-in. Reuse/overlap ambiguity requires review. Trusted external/legacy IDs
   need same namespace/centre checks.
2. Normalise phone/email/name for candidate search without changing raw input. Phone normalisation must keep uncertainty around country code + shared numbers.
3. Generate explainable candidates from exact + fuzzy name signals, preferred names/aliases, phone/email similarity, centre + family context where allowed.
4. Never use first name + mobile as identity key.
5. Never auto-attach ambiguous fuzzy match. Show evidence, score, competing candidates to operator.
6. Allow bounded bulk acceptance only after versioned threshold calibrated against labelled data, no competing candidate within ambiguity margin, precision acceptance tests pass. Show full row list, algorithm version, threshold, actor, undo/reversal evidence.
7. `NOT_A_MATCH` decision = real outcome, not error-file deletion.

## Reconciliation Workspace

Import inbox with durable filters + queues:

`RECEIVED`, `INVALID`, `UNMATCHED`, `SUGGESTIONS_READY`, `MATCHED`,
`TEMPORARY_SUBJECT`, `NEEDS_INFORMATION`, `NOT_A_MATCH`, `PUBLISHED`, `REJECTED`,
`SUPERSEDED`, `WITHDRAWN`.

| From | To | Guard |
|---|---|---|
| `RECEIVED` | `INVALID`, `UNMATCHED`, `SUGGESTIONS_READY` | Current revision; validation/matcher version recorded. |
| `UNMATCHED`, `NEEDS_INFORMATION`, `NOT_A_MATCH` | `SUGGESTIONS_READY` | Authorised reopen reason + current-row CAS. |
| `SUGGESTIONS_READY` | `MATCHED`, `TEMPORARY_SUBJECT`, `NEEDS_INFORMATION`, `NOT_A_MATCH` | Authorised decision + current-row CAS. |
| `MATCHED`, `TEMPORARY_SUBJECT` | `PUBLISHED` | Valid subject link, deduplication key + current-row CAS. |
| `MATCHED`, `TEMPORARY_SUBJECT` | `SUGGESTIONS_READY` | Authorised undo, bounded reason, current-decision CAS, active link/assignment reversal + audit. |
| `PUBLISHED` | `SUGGESTIONS_READY` | Authorised undo creates attendance reversal/replacement evidence, clears current decision via CAS + audit; original event stays immutable. |
| `INVALID`, `UNMATCHED`, `NEEDS_INFORMATION`, `NOT_A_MATCH` | `REJECTED` | Bounded reason + current-row CAS. |
| Any state except `SUPERSEDED`, `WITHDRAWN` | `SUPERSEDED` plus new `RECEIVED` revision | Authenticated higher source revision, predecessor link + current-row CAS. |
| Any state except `SUPERSEDED`, `WITHDRAWN` | `WITHDRAWN` | Authenticated source-owner tombstone, exact revision/sequence, reason + current-row CAS. |

`SUPERSEDED` and `WITHDRAWN` are terminal, excluded from matching/publication.
Tombstone creates no replacement row. If prior revision published, same transaction
creates attendance reversal/replacement requirement; immutable event/evidence stays.
Stale correction/tombstone/replay has zero row or attendance effects.

Each row shows:

- original submitted values beside normalised values;
- source batch, row reference, prior decisions;
- candidate cards with explainable matching signals;
- linked temporary subject or permanent sevadar, if any;
- attendance dates/times, duplicate warnings;
- actions: accept, choose another, create temporary subject, not a match,
  request information, split/review, undo.

Queue supports keyboard navigation, bulk review of identical decisions, filters by centre/status/confidence, clear progress count. Error CSV downloadable as view, never working record or reconciliation authority.

## Bulk Historical Assignment

Bulk assignment supported, not one row at a time:

- Operator filters or picks exact intake rows, source batch/revision, event date range, candidate state, current subject link.
- Operator picks confirmed sevadar or temporary subject, gets preview: row count, dates, centres, duplicate warnings, conflicting targets, records staying unchanged.
- Apply creates one versioned reconciliation decision per row, with shared bulk-
  operation ID, actor, reason and target. Each chunk is one transaction; whole job
  is not atomic. Applied chunks stay durable if later chunk conflicts. Reversal
  uses linked decisions; rows are never deleted.
- Bulk action cannot promote ambiguous fuzzy suggestion merely because rows share name or mobile. All selected rows must meet stated candidate, centre, source, event criteria. Exceptions stay in individual queue.
- Bulk selection resolves source centre, target subject centre, operator placement, promotion scope before preview. Mixed-centre or unauthorised selections split or denied by default. Cross-centre promotion needs explicit dual-scope review.
- UI shows exactly which rows assigned, skipped, conflicted. Supports filtered undo/review without manual CSV maintenance.
- Bulk job cap: 5,000 rows and 10 MiB request. Reject larger selection before
  preview; operator splits it. Preview signs ordered row IDs/versions, source and
  event filters, target, reason, actor/scope and payload hash; expires after 10
  minutes. Apply rejects changed/expired preview.
- Job uses 10-minute renewable lease with owner, heartbeat and monotonic fencing
  epoch. Chunks hold max 250 rows/2 MiB and one transaction capped at 60 seconds.
  Lease expiry lets new worker resume under new epoch; stale worker cannot commit.
- Operation states: `PENDING`, `RUNNING`, `CANCELLING`, `COMPLETED`,
  `COMPLETED_WITH_CONFLICTS`, `CANCELLED`, `EXPIRED`. Chunk states: `PENDING`,
  `LEASED`, `APPLIED`, `CONFLICT`, `CANCELLED`.
- Operation CAS: valid preview `PENDING -> RUNNING`; unstarted expiry
  `PENDING -> EXPIRED`; cancel `PENDING -> CANCELLED` or `RUNNING -> CANCELLING`
  while incrementing fence; settlement `CANCELLING -> CANCELLED`; `RUNNING` reaches
  completed state only after every chunk terminal. Completed/cancelled/expired are
  terminal.
- Chunk CAS: `PENDING -> LEASED` records operation fence/owner/expiry;
  `LEASED -> APPLIED | CONFLICT` only inside transaction rechecking operation
  `RUNNING`, matching fence, live lease and every row version/scope. Any stale/
  invalid row rolls back whole chunk. Expired lease may return `LEASED -> PENDING`
  under higher operation fence. Cancellation changes only `PENDING` and reclaimed
  expired `LEASED` chunks to `CANCELLED`; `APPLIED`/`CONFLICT` remain immutable.
  Old leased worker fails fence. Winner = chunk commit CAS or earlier
  cancel CAS. Job may be partial only between chunks.
- Unique `(operation_id, chunk_id, row_id)` keys and payload hash make replay
  durable. Same operation/payload returns or resumes existing outcomes; changed
  payload rejected. Cancellation stops unleased chunks only; applied chunks need
  audited reversal. Operation/idempotency evidence stays with source decisions and
  cannot be reused within their retention scope.

## Temporary Card Workflow

### First-class gate intake

- Primary action is `Issue temporary card`, not `Create temporary profile`.
- Operator selects centre/event/session, scans or selects available temporary stock
  (or requests on-demand paper output), and enters only details genuinely known.
  Name, mobile, email and photo are optional; UI offers explicit `Unknown`, not dummy
  placeholders.
- Before creation, service searches permitted permanent people and active temporary
  subjects using known signals. Strong existing match becomes selected issue target:
  temporary card binds directly to permanent attendance subject, or reuses existing
  temporary subject. New temporary subject requires audited `NOT_SAME_PERSON`
  override. Ambiguous candidates stay visible but do not block provisional attendance
  when operator records bounded reason.
- Typed command creates `temporary_attendance_subject`, binds
  `temporary_card_assignment`, records source/review date and optionally performs
  current-session check-in, or binds selected existing target without creating
  subject. Subject target is typed `PERMANENT` or `TEMPORARY`. `issue_only` commits
  target/new subject plus assignment in one transaction. `issue_and_check_in` adds
  attendance to same transaction. Any create, card bind or attendance failure rolls
  back all effects.
- Issue command idempotency key is unique by centre + operation kind and binds full
  payload hash, actor/scope and result for temporary-assignment retention. Exact
  replay returns same subject/card/attendance outcome; changed payload rejects.
  Server issues signed operation token with issued-at and maximum 24-hour validity.
  After payload/result expiry, retain non-sensitive key digest, centre, operation kind
  and expiry tombstone for 30 days. Expired signed token always rejects even after
  tombstone purge; new action needs new token and repeats candidate/card-state checks.
  Concurrent card bind rejects without duplicate subject or assignment.
- Human display uses issuer-scoped temporary code. It must not populate permanent
  member/sevadar name or mobile fields.
- Card face uses approved, polished temporary template such as `TEMP CARD ONLY`,
  centre/issuer label and safe display code. Artwork is template asset, not uploaded
  fake headshot. QR/bearer reference remains opaque and separate from display code.
- Centres may preprint bounded blank temporary stock or generate on-demand paper
  sheets. Stock and on-demand modes use same assignment/expiry/return history.
- On-demand mode records immutable generated-output attempt and explicit physical
  print result. Rendering never marks printed or handed over. Render must succeed
  before issue command commits; print failure remains visible and retries output
  against same subject/card assignment, never creates replacement dummy profile.
  Renderer stages bytes as non-authorising output. One DB transaction publishes
  output metadata/link and subject/card/attendance effects; commit makes bearer
  reference active. DB failure leaves no active assignment and sends staged bytes to
  bounded idempotent orphan cleanup. Storage/finalisation failure rolls back DB.
  If card is not handed over, revoke assignment; attendance remains unless separately
  corrected with reversal evidence.
- Workspace shows issued, checked-in, due-return, expired and unresolved-promotion
  queues with one-click return/revoke and clear next action.

- Print bounded card stock with only issuer-scoped temporary card code + opaque high-entropy QR/check-in reference. No name or photo needed. Human-readable code = non-authorising display identifier. Anonymous or remote check-in needs high-entropy reference. Treat any usable bearer value as secret.
- Bind reference to issuer, centre, assignment, event/session, expiry. Session window
  configured by Attendance Operations, capped at 24 hours. Nonce transitions:

| From | To | Guard |
|---|---|---|
| `ISSUED` | `CHECKED_IN` | Active assignment/session, atomic consume + current nonce CAS. |
| `ISSUED` | `REVOKED`, `EXPIRED` | Authorised revoke or server expiry CAS. |
| `CHECKED_IN` | `CHECKED_OUT` | Same assignment/session + current nonce CAS. |
| `CHECKED_IN` | `REVOKED`, `EXPIRED` | Authorised revoke/expiry; attendance stays until audited correction. |

`CHECKED_OUT`, `REVOKED`, `EXPIRED` are terminal. Exact idempotency key + payload
replay within five minutes returns original result. After five minutes key reuse
rejects; different key cannot repeat transition. Checkout is distinct transition.
Persist key digest, payload hash, result, transition time and assignment/session
scope for assignment retention. Second session needs new server-issued nonce. Never
expose internal IDs or log code/reference.
- Assign card to typed selected target at gate/intake: reviewed existing permanent
  attendance subject, reviewed existing temporary subject, or newly created temporary
  subject only after candidate guard/override.
- `issue_and_check_in` records attendance against selected typed subject and card
  assignment in same transaction. `issue_only` records no attendance.
- Card = bearer credential: proves possession of card, not person's identity, not eligibility for unrelated access.
- Require assignment expiry, return/revoke, atomic one-active-assignment uniqueness, duplicate-use detection, operator evidence. Concurrent attempts to bind one code reject or enter explicit review state. Never reuse code without closing previous assignment.
- Card assignment lifecycle is independent from attendance nonce state:
  `ASSIGNED -> RETURNED | REVOKED | EXPIRED`. Return requires current assignment,
  actor/time and compare-and-swap; exact replay returns same result, stale/concurrent
  return rejects. All three terminal states block further bearer use. Checkout does
  not imply physical return.
- When form arrives, reconcile its temporary card code + submitted details to provisional subject. Link or promote to real member/sevadar only after centre/ownership review. Preserve provisional subject, card, attendance history.
- If no form arrives, keep attendance against provisional subject with unresolved status. Do not create fake permanent sevadar to make row fit.

### Link, promote or merge

- `Link existing`: attach temporary subject projection to reviewed existing
  member/sevadar. Preserve original temporary subject, card assignment and attendance
  event; current reporting projection points to permanent subject once. Command
  includes subject/target/link revisions and idempotency key; exact replay returns
  same link and stale/conflicting target rolls back.
- `Promote new`: after actual application details arrive, run Spec 03 duplicate
  review, create permanent Member/Sevadar and link projection atomically. Permanent
  card request is separate; temporary card does not silently become permanent ID.
  Command carries temporary subject/candidate revisions and payload-bound idempotency
  key. Exact replay returns same permanent/link result; changed or stale payload
  rejects with no partial profile.
- `Merge duplicate`: if permanent profile was created separately, use Spec 03 merge
  service with temporary-subject/link/card/attendance conflict checks. No manual row
  reassignment or deletion. Merge command locks source/survivor/dependent revisions,
  commits one mapping/projection transaction and uses payload-bound idempotency key.
  Exact replay returns same survivor mapping; changed payload rejects.
- Ambiguous candidates, cross-centre ownership, active credential conflict or partial
  dependent-record failure quarantine transition for review with no partial links.
- Link/promotion/merge records actor, source application/form reference, before/after
  subject revision and reversible pre-production mapping. Attendance count remains
  one through canonical subject projection.

## Attendance Publication

- Import validation + matching never silently mutate permanent attendance.
- If source row matches existing validated gate event, attach import evidence + reconciliation decision to that event. Do not create second attendance row. Otherwise publishing creates attendance with `IMPORT` provenance, source batch/row/revision links, event time, recorded time, reconciliation decision. Gate scans use `CARD_SCAN` only when card/assignment server-validated. Unvalidated codes rejected, cannot create attendance.
- Deduplication symmetric: import published first stores its logical event/assignment correlation; later validated gate scan checks same key and attaches scan evidence instead of creating second event. Gate scan published first handled by equivalent import lookup.
- Database unique canonical `(organisation, site, logical-event, assignment/session)`
  correlation plus atomic create-or-attach closes concurrent import/scan race; loser
  attaches evidence to winner, never inserts second attendance.
- Duplicate imports idempotent across batches by organisation, site, source issuer, stable logical row/event key, event correlation. Revision/content hash describe source supersession, not new event keys. Corrected source rows supersede prior revisions through explicit predecessor link, never silently create second event.
- Later match or promotion creates audited subject-link/replacement projection to surviving member/sevadar. Original event subject stays immutable. Reports count one event through canonical subject projection and expose link/reversal history separately. Source or provisional evidence never erased.
- Corrections use reversal/replacement evidence, not destructive edits.

## Security and Operations

- Restrict raw PII + candidate search to authorised centre-scoped operators.
- Do not expose mobile/email in QR URLs, card faces, audit logs or exports unless role explicitly permits.
- Rate-limit fuzzy candidate queries. Bound candidate count per row.
- Require centre-scoped issuer/alias resolution. Prevent copied temporary codes resolving outside their active assignment.
- Record match algorithm version + score inputs without storing needless duplicate copies of sensitive data.
- Provide audit report for unresolved rows, temporary subjects, accepted fuzzy matches, reversals, operator concentration.
- Close batch when all rows reach `PUBLISHED`, `REJECTED`, `SUPERSEDED` or
  `WITHDRAWN`; unresolved rows need owner/review date and auto-close at 12 months.
- Gate-created temporary subject has independent `collected_at`, owner and review
  date even when no import batch exists. Assignment expiry starts unresolved review.
  Normal raw identity/contact purge is last assignment close or link/promotion
  resolution +12 months; absolute local limit is earliest subject collection +24
  months. Named legal hold is only exception.
- Purge removes temporary name/mobile/email/photo/search values and direct candidate
  evidence while retaining random subject ID, attendance/card event links and redacted
  decision/audit integrity. No-form unresolved subject does not keep PII indefinitely;
  attendance remains attributable to anonymous provisional subject after purge.
- Raw intake PII normal purge = batch close +12 months; absolute local limit =
  immutable earliest signed source collection time +24 months. Renewal cannot extend
  absolute limit. Missing/ambiguous source collection time enters restricted
  `RETENTION_UNKNOWN` quarantine, cannot match/publish, and is purged within 30 days
  unless corrected or covered by named legal hold. Valid legal hold pauses
  deletion only for named data and gets quarterly review/expiry.
- Purge source files, inbox/staging/quarantine, raw/normalised values, candidate
  evidence, caches, exports, backups and dataset keys. Delete direct/low-entropy PII-
  derived hashes; keyed PII hashes use dataset key destroyed at purge. Retain only
  non-PII random IDs, redacted event/subject links, decisions and audit integrity. Missing source deletion
  receipt sets `SOURCE_DELETION_UNVERIFIED`, but without legal hold
  cannot prevent 24-month local key/copy destruction.

## Acceptance Evidence

- Historical import stays fully queryable in SIMS after source file removed. No error CSV needed to continue work.
- Typos + nicknames produce ranked, explainable suggestions without silent attachment.
- Temporary-card attendance usable before form arrives, stays linked after later reconciliation.
- Data-entry operator can create provisional subject, bind card and check in through
  one reviewed action without dummy name, mobile, email or fake profile image.
- Temporary card output renders approved template asset and never creates/overwrites
  profile photo or permanent card record.
- On-demand render/print failure retries same assignment and never implies physical
  success, handover or second provisional subject.
- Human-readable temporary codes cannot authorise anonymous remote check-in. Usable references meet entropy, expiry, nonce, rate-limit, replay tests.
- Repeated requests within one event/session idempotent. New sessions need new nonce or explicit operator decision.
- Temporary subject promotable or linkable without dropping attendance, card history, source values, audit evidence.
- Link-existing, promote-new and merge-duplicate paths preserve one attendance count,
  original provisional evidence and credential history under replay/concurrency tests.
- Re-running same import creates no duplicate attendance or queue rows.
- Re-importing corrected source row creates linked revision, not duplicate event or silent overwrite.
- Temporary code replay, concurrent assignment, wrong-centre use rejected or quarantined with explicit evidence.
- Operators can review, bulk-accept, reject, defer, reverse decisions from one centre-scoped workspace.
- Concurrent decisions on one intake row produce visible version conflict, not silent last-write-wins.
- Crash, lease expiry and cancellation tests prove applied chunks stay once, stale
  workers cannot commit, conflicted chunks change no rows, exact replay resumes and
  changed-payload replay fails.
- Correction/tombstone tests prove terminal supersession/withdrawal, no replacement
  row for tombstone, published-event reversal requirement and stale replay no-op.
- Nonce tests cover every allowed/denied transition, exact five-minute replay,
  terminality and bind/revoke/expiry races.
- Assignment-return tests cover checkout-without-return, exact replay, stale/concurrent
  return, terminal bearer denial and later code reuse only after closed assignment.
- Retention tests cover batch closure, delayed imports, missing timestamps, named
  legal hold, normal +12-month purge, earliest-collection +24-month key/copy
  destruction and redacted audit survival.
- Gate-only retention tests cover no import batch/form, assignment expiry, link/
  promotion clock, raw temporary PII purge and anonymous attendance continuity.

## Alternatives, Migration Impact and Open Risks

- Keep external error CSV reconciliation: lowest initial change, but keeps duplicated records + unowned correction history.
- Auto-attach fuzzy matches: faster for clean data, but unsafe for shared mobiles, nicknames, small community. Rejected.
- Recommended in-SIMS queue: needs staging/source-row migration, bounded bulk operations, candidate scoring, operator training.

Migration impact: existing error CSVs + external intake exports need source manifests, row keys, checksum/revision mapping before import. Open risks: poor source data, shared contact details, temporary-card misuse, unresolved subjects. All stay visible states with owners + review dates.

Pilot migration must inventory dummy v1 profiles/cards before import. Do not
automatically convert every "Temp" name/photo: reviewed evidence must distinguish
provisional workaround from real person. Preserve source IDs and quarantine
ambiguity. Capture pilot dates, operators, issue/check-in/promotion counts, defects,
rollback and named sign-off before claiming v2 pilot success.

## Amendment 2026-11-15: Legacy attendance import

Owner decisions, 2026-11-15. They make the attendance import safe for a large legacy
QR history. The text above stays as approved. Where it disagrees with this amendment
for import rows, this amendment wins. Temporary cards and temporary subjects keep
their rules above, including their own expiry and purge.

1. Match and publish are one action. An operator match creates or links the
   attendance record at once. There is no separate publish step.
2. Undo after a match voids the attendance copy that the import created. The voided
   record stays for audit and never counts in totals or reports. A later rematch
   creates a new attendance row. An attendance record that existed before the import
   is never voided by an undo.
3. Matching allows a sevadar of any status. An inactive or blocked sevadar can
   receive old attendance.
4. The CSV event key is the source row ID plus the check-in minute, in UTC. The
   source row reference keeps the original ID.
5. Only a missing or unreadable check-in makes a row invalid. Every other problem is
   a warning or a note for the operator.
6. The repeated daylight-saving hour takes its first occurrence and shows a warning.
7. Attendance of the chosen sevadar in the same minute is linked, not duplicated.
   Other attendance on the same day is added as a new record.
8. An import row with no check-out is stored with an end time equal to its start
   time, so it is never an open session. It shows as "Not checked out".
9. Import rows have no automatic retention reject and no automatic erase. Raw values,
   decisions and links stay. An operator delete hides a row and keeps it. This replaces the
   12-month and 24-month limits above for import rows only.
10. Bulk actions have no leases, fences or stored previews. Every operator action, one
    row or many, can be undone as a whole.
11. A contractor or delivery visitor with no likeness to any sevadar gets the tag
    "Likely contractor". The system sets it, and an operator can set or clear it. The
    queue hides tagged rows by default and shows a count and a filter. The tag never
    matches or rejects a row by itself. A system tag is worked out again when
    matching runs again. An operator choice is never changed by the system.
12. A row whose attendance is already in SIMS takes the state ALREADY_RECORDED. This
    needs exactly one sevadar with the same first name and mobile, and that sevadar
    must have attendance that is not void in the same minute. The row is linked and
    creates no attendance. An operator can undo it like a match.
13. Temporary subjects are not import candidates.
14. The import has its own five permissions: `attendance_import.read`, `.upload`,
    `.match`, `.delete` and `.bulk`. Only the national administrator role holds them,
    and `.read` is not inherited by view-only roles.
15. Every sevadar held in this database is a match candidate and a search result,
    whatever their home centre or status. There is no placement condition and no
    second review at another centre. For import rows this replaces the dual-scope
    review above. The attendance is always recorded at this database's centre. A
    sevadar of another centre shows "Centre: {name}", like every sevadar.

## Note 2026-12-23: Temporary profiles

The owner's decisions of 2026-12-23 replace the temporary-card part of this
decision: the Temporary Card Workflow section and the temporary-card rules in the
other sections.

1. A temporary profile becomes a sevadar profile with no name and no contact
   details. It has a normal card ID and QR code.
2. QR check-in and check-out work like a normal ID card and need `attendance.qr`.
   Attendance recorded by hand needs its own permission,
   `temporary_profile.manual`.
3. There is no expiry. The 24-hour event-and-session pass goes.
4. The profile is flagged for the data team when it is still not linked after
   more than 5 check-ins on 5 distinct days, or when more than 14 calendar days
   have passed since its first check-in.
5. Its attendance goes into the normal attendance table. No total, count, usual
   report or export includes it until the profile is linked.
6. A later decision and PR give the full design. The temporary tables and routes
   stay until that PR.

Migration 0170 moves the temporary profile routes to `temporary_profile.read`,
`temporary_profile.write` and `temporary_profile.manual`, and removes
`attendance.import`.
