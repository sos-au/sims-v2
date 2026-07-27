# Decision 022: Attendance Intake Reconciliation and Temporary Cards

Status: Review
Date: 2026-07-27
Owner: Lead developer
Approvers: Attendance Operations, Product, Security, QA
Related: Decisions 005, 016, 020 and 024

## Decision Requested

Retire separate intake app role. Keep historical submissions. Store raw submissions + every matching decision in SIMS. Temporary gate cards = provisional attendance credentials, not silently faked permanent identities.

## Problem

Intake form take free-text first name, last name, mobile, email. Import use first name + mobile as lookup key. Typos, family-shared mobiles, nicknames, messy formatting make unmatched rows → error CSV → fixed outside SIMS → reimported. Lose workflow history. Unresolved work hard to own.

V1 card printing separate defect: PDF generation auto-marks rows printed, hides them from next selection, makes printer-error recovery manual per-row reversal. Temporary-card support must not inherit either workflow.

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
- Assign card to `temporary_attendance_subject` at gate or during intake.
- Record attendance against temporary subject/card assignment immediately.
- Card = bearer credential: proves possession of card, not person's identity, not eligibility for unrelated access.
- Require assignment expiry, return/revoke, atomic one-active-assignment uniqueness, duplicate-use detection, operator evidence. Concurrent attempts to bind one code reject or enter explicit review state. Never reuse code without closing previous assignment.
- When form arrives, reconcile its temporary card code + submitted details to provisional subject. Link or promote to real member/sevadar only after centre/ownership review. Preserve provisional subject, card, attendance history.
- If no form arrives, keep attendance against provisional subject with unresolved status. Do not create fake permanent sevadar to make row fit.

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
- Human-readable temporary codes cannot authorise anonymous remote check-in. Usable references meet entropy, expiry, nonce, rate-limit, replay tests.
- Repeated requests within one event/session idempotent. New sessions need new nonce or explicit operator decision.
- Temporary subject promotable or linkable without dropping attendance, card history, source values, audit evidence.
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
- Retention tests cover batch closure, delayed imports, missing timestamps, named
  legal hold, normal +12-month purge, earliest-collection +24-month key/copy
  destruction and redacted audit survival.

## Alternatives, Migration Impact and Open Risks

- Keep external error CSV reconciliation: lowest initial change, but keeps duplicated records + unowned correction history.
- Auto-attach fuzzy matches: faster for clean data, but unsafe for shared mobiles, nicknames, small community. Rejected.
- Recommended in-SIMS queue: needs staging/source-row migration, bounded bulk operations, candidate scoring, operator training.

Migration impact: existing error CSVs + external intake exports need source manifests, row keys, checksum/revision mapping before import. Open risks: poor source data, shared contact details, temporary-card misuse, unresolved subjects. All stay visible states with owners + review dates.

Source already caveman-compressed. No fluff left to cut — every sentence carry technical substance. Returned unchanged.