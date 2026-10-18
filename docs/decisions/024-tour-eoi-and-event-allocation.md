# Decision 024: Tour EOI and Event Allocation

Status: Accepted
Date: 2026-07-27
Owner: Lead developer
Approvers: Tour Management, Attendance Operations, Product, Security, QA
Related: Decisions 005, 016, 017, 018, 020, 022, 028 and 032
Amended by: [Decision 037](037-tour-eoi-pull-sync.md) — the LAN application may
make one read-only HTTPS call to the tour EOI integration API and mirror its
submissions. The signed bundle import and the rest of this record stand.
Accepted: 2026-08-02 by user approval; defaults remain in force pending package
implementation evidence.

Retirement gate: Decision 024 is accepted for non-availability scope. Decision 032
retires sevadar skills from v2 and removes them from Tour capability requirements.
Availability retirement preparation is gated on Decision 028 being `Accepted` and
AV-04-13 being `ACCEPTED`; the exclusion becomes active only at `RETIREMENT_ACTIVE`.

## Decision Requested

Bring Master Tour expression-of-interest (EOI), attendance cut-off analysis, capacity planning, final seva allocation into SIMS. No live Google Form or Excel workbook as authoritative database.

## Current Process and Pain Points

Master Tour recurring event: now annual, before every three-four years. EOI form opens, each sevadar submits one response with card ID (Sevadar ID), name, email, mobile. No card = maybe random number. Management reconciles responses against sevadar records and attendance, applies date/day/minimum-attendance criteria, weighs experience, professional qualifications, WWCC/other certificates, prior seva experience, then makes final list and allocation in Excel before recording in SIMS.

Current failure points:

- Google Form responses change while form open; no reliable frozen "latest" slice for eligibility decisions.
- Card IDs, names, emails, mobile numbers hold typos or shared/family values.
- Interstate sevadars may have no card ID.
- Random values as card IDs make false exact matches.
- Attendance and EOI merging makes unresolved rows outside SIMS.
- Excel becomes second source of truth for final selection and allocation.

## Source-of-Truth Model

- `tour_cycle`: event identity, recurrence, EOI open/close times, centre/site scope, attendance cut-off policy, lifecycle.
- `tour_cycle_version`: cycle, monotonic version, frozen input set, current pointer,
  lifecycle. Version states: `DRAFT`, `FROZEN`, `ELIGIBILITY_RUNNING`,
  `ELIGIBILITY_READY`, `ALLOCATION_STAGING`, `PUBLISHED`, `SUPERSEDED`, `CANCELLED`.
  After cycle publication, corrections make next non-authoritative `DRAFT` while
  prior `PUBLISHED` version stays current.
- `tour_eoi_source`: source system/form identity, issuer namespace, field mapping, field-mapping version/hash, extraction method, last successful capture, credential ownership.
- `tour_eoi_snapshot`: source revision, captured-at time, response count, source hash, field-mapping hash, form status, freeze time, ingestion epoch, snapshot state. Snapshot states: `OPEN`, `FREEZE_REQUESTED`, `FROZEN`, `FREEZE_FAILED`, `INCOMPLETE`; only `FROZEN` may publish. Snapshot and result hashes use SHA-256 over RFC 8785 canonical UTF-8 manifests with algorithm/version stored.
- `tour_eoi_record`: immutable raw response values, source response/row key, revision/supersession, normalised search values, raw card value, random/invalid marker, source timestamps, content hash, source sequence/cursor, reconciliation state.
- `tour_eoi_candidate` and `tour_eoi_decision`: ranked matches, explainable signals, algorithm version, selected target, actor, reason, conflict/version, reversal.
- `tour_attendance_eligibility_run`: frozen EOI snapshot, frozen attendance snapshot, frozen subject-link/capability input revisions, criteria version, run timestamp, immutable evaluator version/hash, result hash, status. States: `QUEUED -> RUNNING -> SUCCEEDED -> APPROVED`; `RUNNING -> FAILED`; pre-approval states may `CANCELLED`; input supersession changes `SUCCEEDED`/`APPROVED -> SUPERSEDED`. Only `APPROVED` feeds allocation.
- `tour_attendance_snapshot`: source revision, centre/site scope, exclusive event-time cutoff and timezone/DST rules, ordered event IDs, included/excluded event counts, manifest hash, freeze epoch, capture time. Manifest covers event content hashes and input status so replay and concurrent-write tests prove exact attendance slice.
- `tour_requirement`: seva/role requirement, headcount, experience, qualifications, certificate rules and prior-seva rules. Retired availability and skills are not Tour inputs.
- `tour_allocation`: selected EOI/sevadar, assigned seva/role, requirement link, allocation state, override reason, actor, published version. Allocation-set states: `DRAFT -> STAGING -> READY -> PUBLISHED`; pre-publication may `CANCELLED`; replaced `PUBLISHED -> SUPERSEDED`. Row chunks never authoritative until set publish CAS.
- `tour_prashad`: published tour version/allocation-set, selected sevadar, positive
  allocated quantity, approved unit code, distribution state/time/actor, bounded non-
  sensitive operational reason code and correction/reversal link. One active
  allocation per tour version and sevadar. Free text, dietary and health data banned.
  `ALLOCATED -> DISTRIBUTED`; undistributed row may become `CANCELLED`; correction or
  reversal preserves prior evidence rather than deleting/overwriting it.

`tour_cycle` uses explicit states `DRAFT`, `OPEN`, `FREEZE_REQUESTED`, `FROZEN`, `PUBLISHED`, `CANCELLED`, `ABANDONED`. `CANCELLED` reachable only from `DRAFT`, `OPEN`, `FREEZE_REQUESTED` or `FROZEN` through `tour.cancel`, current-cycle compare-and-swap, bounded reason, independent approval and immutable audit. Stops ingestion, invalidates unpublished runs/allocations, starts retention; not purge. Published cycle cannot cancel: correction makes superseding snapshot/run/allocation version.
Atomic cycle transitions: `DRAFT -> OPEN -> FREEZE_REQUESTED -> FROZEN ->
PUBLISHED`; `FREEZE_FAILED` returns cycle to `OPEN` under new epoch. `ABANDONED` is
scheduled terminal transition from stale `DRAFT`/`OPEN`, or `FROZEN` after 90-day
publish window/absolute active cap. Renewal is <=90 days within cap. Expired or
abandoned freeze rejects eligibility/publish CAS and purges inputs per retention.
First version needs cycle `FROZEN`; successor under published cycle needs successor
version `FROZEN`. Only cycle `PUBLISHED` with current allocation-set pointer is authority.

Cycle state governs first publication. Version state governs correction/republish:
published cycle stays `PUBLISHED`, prior version stays current while next version
freezes/runs/stages, then one CAS swaps current version and supersedes predecessor.
No cycle reopening.

Raw source values, reconciliation views, exports need `sensitive.read` plus centre/scope policy; deny tests cover each raw name, email, mobile, card, free text field. Normalised values and candidate scores are derived evidence, not replacements for submission.

## EOI Row States

Every transition records source revision, actor/system, reason and operation key.

| From | To | Guard |
|---|---|---|
| `RECEIVED` | `VALIDATED` | Schema/source validation passed. |
| `VALIDATED` | `UNMATCHED`, `SUGGESTIONS_READY`, `INVALID`, `DUPLICATE` | Versioned matcher/validator result. |
| `UNMATCHED`, `NEEDS_INFORMATION`, `NOT_A_MATCH` | `SUGGESTIONS_READY` | Cycle `OPEN` or editable successor version `DRAFT` under published cycle; explicit reopen reason + fresh operation key. |
| `SUGGESTIONS_READY` | `MATCHED`, `NOT_A_MATCH`, `NEEDS_INFORMATION` | Current-row CAS and authorised reviewer. |
| `SUGGESTIONS_READY`, `MATCHED` | `DUPLICATE` | Explicit consolidation, selected survivor, bounded reason and current-row CAS. |
| `DUPLICATE` | `SUGGESTIONS_READY` | Survivor inactive/corrected or consolidation error; current row + survivor CAS, bounded reason, independent reviewer + audit. |
| `UNMATCHED`, `NEEDS_INFORMATION`, `NOT_A_MATCH` | `REJECTED` | `eoi.reject`, bounded reason and immutable audit. |
| `MATCHED` | `NEEDS_INFORMATION`, `NOT_A_MATCH` | `eoi.match.revise`, current-decision CAS, reason and independent second reviewer. |
| `RECEIVED`, `VALIDATED`, `UNMATCHED`, `SUGGESTIONS_READY`, `INVALID`, `DUPLICATE`, `MATCHED`, `NEEDS_INFORMATION`, `NOT_A_MATCH`, `REJECTED` | `SUPERSEDED` plus new `RECEIVED` revision | Signed correction with strictly higher revision and current-revision CAS. |
| `RECEIVED`, `VALIDATED`, `UNMATCHED`, `SUGGESTIONS_READY`, `INVALID`, `DUPLICATE`, `MATCHED`, `NEEDS_INFORMATION`, `NOT_A_MATCH`, `REJECTED` | `WITHDRAWN` | Signed source-owner tombstone with exact current revision/sequence, bounded reason and current-revision CAS. |

`DUPLICATE` means duplicate source/event evidence; `NOT_A_MATCH` means reviewer
decided row does not identify proposed subject. No state deletes raw response.
Frozen/published corrections or tombstones make superseding snapshot/run, never
mutate frozen hash. Tombstone makes no replacement `RECEIVED` row. Transition out
of `MATCHED` clears active sevadar reservation atomically. Correction/withdrawal
cancels affected unpublished run/set or supersedes completed non-current evidence.
Separate immutable impact record carries `RERUN_REQUIRED` or `REPUBLISH_REQUIRED`;
these are not run/allocation states. Current `PUBLISHED` set stays authoritative,
flagged by impact record, until replacement wins final pointer CAS. Withdrawal never
removes current published authority directly. Publish CAS checks current EOI snapshot hash and row
revisions. Allocation/audit history stays immutable/redacted after raw PII purge.

## Ingestion Recommendation

One staging contract, two capture modes:

### Default: scheduled bundle import

- Management or approved relay exports Google Form responses to authenticated/signed CSV/JSON bundle. Checksum verifies transfer integrity only; does not replace signature verification, issuer validation or key rotation.
- Initial bundle limits: 10,000 responses, 25 MiB, 10 minutes per import; bigger captures split into ordered bundles with durable progress.
- Signed envelope covers canonical payload bytes, issuer, organisation, site, form/namespace, cycle, source sequence, previous sequence, response revisions, payload hash, key ID, algorithm, creation time. Signature verification and trusted-key rotation happen before checksum comparison or row processing.
- JSON manifests use UTF-8 RFC 8785 canonicalisation; CSV payloads use UTF-8, LF line endings, explicit quoting, unique headers. Duplicate fields/headers, unsupported algorithms or unknown key IDs rejected. Allow-list is Ed25519 signatures with SHA-256 payload hashes until accepted decision changes it.
- Before staging, verify signed organisation, destination site, form/namespace, cycle against local instance allow-list; mismatches quarantined with no row effects.
- Local SIMS operator drops bundle into import inbox during nightly window; no Google credentials or direct internet dependency in LAN application.
- Import idempotent by source issuer, form/cycle, response key, revision.
- Source response key has unique operation/row key per cycle. Bundle chunks max 250
  rows; each transaction writes immutable `STAGED` claims/outcomes under import ID
  and fence. Staged rows not matchable/current; accepted cursor stays unchanged.
  Identical content is replay; same-revision/different-hash conflicts quarantine;
  revisions increase strictly.
- After expected chunks, count/hash/sequence manifest verifies. One fenced transaction
  CAS-checks cycle/version/cancellation epoch, prior accepted sequence and all staged
  chunk digests; writes candidate high-water + durable journal outbox. External-
  anchor acknowledgement enters fenced `FINALISING`. Final pointer transaction
  repeats cycle ID/state/version, cancellation epoch, import fence, accepted prior
  sequence/hash and staged manifest CAS, then marks `ACCEPTED`, advances visible
  high-water and exposes rows. Freeze/cancellation first block new staging, then
  drain `FINALISING`; they cannot advance epoch across acknowledged finaliser. If
  final pointer cannot commit after acknowledgement, write signed anchor abort outcome
  and matching DB `ABORTED` state before freeze/cancel proceeds. Crash before acknowledgement replays outbox;
  failed/abandoned staging has zero current-row effect.
- Accepted source sequence high-water marks anchored in protected append-only journal outside restorable application database. Restore reconciliation needs exact sequence and hash equality both directions; behind, ahead or divergent state fails closed until approved snapshot restored or reconciled without ingest.
- Each bundle carries monotonic source sequence/cursor. Delayed/replayed bundles older
  than accepted sequence quarantine. Sequence gaps and all later bundles buffer with
  zero staged/current row effects, bounded to 100 bundles/100 MiB/24 hours. After gap
  fill or signed source-owner closure, process buffered bundles strictly in sequence.
  Overflow quarantines before row processing.
- Bundle older than accepted sequence is replay. Higher response revision still waits
  for its signed bundle sequence; missing ranges stay visible until filled/closed.
- Signed source-owner tombstone withdraws response key/revision with reason, issuer, sequence. Tombstone atomically supersedes matched decisions, excludes row from future snapshots, marks affected allocations for republish; must compare-and-swap exact current revision. Stale tombstone quarantined with no row effects. Raw evidence stays retained for audit. Withdrawal and replay tests cover late tombstones.
- Recommended default: suits volunteer-operated centres, offline deployment, planned support windows.

### Optional: near-real-time relay

- Separately hosted relay fetches responses and delivers signed append-only bundles at configured interval, such as 15 or 30 minutes.
- LAN SIMS accepts bundles through same staging path; does not call Google directly or make live form response authoritative.
- Relay outage, delayed bundle, duplicate bundle states visible and do not block last accepted snapshot.

Near-real-time capture improves visibility while form open but does not replace final freeze. Nightly import enough for first supported path.

## Snapshot and Freeze Workflow

1. Make `tour_cycle` with EOI and attendance cut-off times and criteria draft.
2. Ingest open-form responses into `OPEN` snapshots; show capture time, response count, source revision, last successful bundle.
3. Reconcile exact and suggested matches while EOI open. New revisions update queue but do not rewrite earlier decisions.
4. At EOI close, acquire 15-minute heartbeat lease and CAS last accepted sequence.
   Stop new EOI imports; attendance stays open to its own cut-off. Drain EOI writes,
   ingest final rows under fenced epoch and reject stale writer epoch.
5. Verify signed status, row manifest, count, hash and sequence. Unresolved gap blocks
   freeze. Signed source-owner gap closure makes immutable `INCOMPLETE` snapshot;
   independent exception may permit planning only, never eligibility/publication.
6. No gaps: make `FREEZE_REQUESTED`. Verification success atomically makes
   `FROZEN` only after CAS of cycle ID/state/version, cancellation epoch, accepted
   source sequence/hash and live freeze lease/fence. Failure/lease expiry makes
   `FREEZE_FAILED` with evidence. Retry uses new epoch. Later gap fill makes new
   request; never mutates prior hash. Concurrent cancellation increments epoch and
   makes stale freeze commit fail.
7. At attendance cut-off, acquire separate lease/epoch, stop attendance writes,
   drain corrections, CAS accepted revision and make independently verified
   attendance `FROZEN`/`FREEZE_FAILED` snapshot.
8. Pin frozen EOI, attendance, subject-link, experience, qualifications,
   certificates, prior-seva hashes, criteria/evaluator version and
   operator approval in one eligibility-run transaction.
9. Run eligibility/capacity only from all-`FROZEN` pinned inputs.
10. Late correction makes superseding snapshot/run and cannot silently alter
    unpublished or published selection.

## Reconciliation Rules

1. Resolve card ID only when it matches preserved alias in correct issuer, organisation, centre/site, cycle scope.
2. Treat random, malformed or unrecognised card values as non-identifying input; retain raw value and show as warning.
3. Use exact trusted external response identity, email/mobile, name/alias/family signals only for candidate generation, never as unreviewed identity key.
4. Interstate or cardless sevadars enter same candidate queue without special manual spreadsheets.
5. Show candidate reasons, score, competing candidates, source values side by side. Ambiguous rows stay unresolved until operator decides.
6. Bulk preview validates selected row/candidate revisions, source/home/tour/
   requirement scope, operator permission and target. Mixed/unauthorised rows
   denied; exceptions stay individual.
7. Each chunk transaction locks rows and `(cycle, target_sevadar, active=true)`.
   If several rows represent one sevadar, reviewer selects one survivor first;
   transaction marks others audited `DUPLICATE`, then makes survivor `MATCHED`
   decision/reservation and per-row outcomes. Any stale/conflicting row rolls back
   entire chunk. Jobs may finish partial only between durable chunks.
8. One active `MATCHED` row per sevadar/cycle is database-enforced and rechecked at
   publish. Bulk operation has shared ID, unique row/chunk keys, bounded chunks,
   replay-safe outcomes and audited reversal.

## Attendance Eligibility

Criteria versioned per tour cycle and evaluated from frozen attendance snapshot. Supported criteria:

- date range and attendance event type;
- weekdays or day-pattern requirements;
- minimum sessions, days, hours or attendance percentage;
- attendance percentage is qualifying attended sessions divided by scheduled, non-cancelled sessions in candidate scope; duplicates, reversals and cancelled sessions excluded. Unknown or unlinked provisional events excluded from numerator and denominator and produce `PROVISIONAL_EVIDENCE`; publication blocked. `eligibility.override` cannot attach or count unlinked provisional attendance. Audited subject-link reconciliation must freeze new subject-link snapshot and run eligibility again. Partial sessions count only when their versioned duration threshold met. If denominator zero, percentage undefined, result is `INSUFFICIENT_EVIDENCE`, publication blocked;
- `event_at` authoritative for inclusion; `recorded_at` is provenance only.
  Snapshot cut-off always exclusive. Criteria date/session ranges separately
  declare inclusive/exclusive start/end, centre timezone/DST, late-arrival and
  reversal rules.
- Missing `event_at` excludes event from automatic eligibility and sends it to manual review; `recorded_at` never a fallback for event-time inclusion.
- inclusion/exclusion of manual, QR, import, unknown, provisional attendance;
- confidence is versioned source-quality value (`HIGH`, `MEDIUM`, `LOW` or `UNKNOWN`) with explicit threshold treatment and missing-value behaviour;
- centre/site scope and approved cross-centre participation;
- explicit treatment of corrected, reversed, duplicate events.

Historical attendance assignment reuses Decision 022's staged operation contract. Each selected event carries source and subject-link revisions; commit does centre/scope and compare-and-swap checks, records per-row outcomes, supports audited reversal. Stale or conflicting rows fail without changing newer links.

EOI close boundary is exclusive source-time instant normalised to UTC with form/source timezone and DST rules recorded. Responses submitted before `closed_at` eligible for frozen EOI snapshot; later responses/corrections are late revisions and need explicit rerun. Missing, malformed or ambiguous response timestamps enter `NEEDS_INFORMATION` and stay excluded from automatic eligibility until manually resolved; no fallback timestamp inferred. Boundary, DST, missing-timestamp cases table-tested. Attendance uses its declared event-time cutoff independently, with recorded time retained as provenance.

Each result explains included events, excluded events, missing evidence, threshold calculation, review status. Outcome override needs `eligibility.override`, bounded reason, independent approval, current-input compare-and-swap. Records before/after evidence and forces new eligibility run; audit reason alone cannot bypass criteria.

## Capacity and Allocation

- Define required headcount by seva area, role, shift or event period before final selection.
- Match eligible candidates against experience, professional qualifications, WWCC/other certificates and prior Master Tour seva. Certificate and qualification validity evaluated as-of each assigned event/shift start and end; expiry before service makes candidate ineligible and is covered by boundary tests. Retired availability and skills are not evaluated.
- Show unmet requirements, over-allocation, certificate expiry, conflicts before publication.
- Allow constrained manual override only to explicit `allocation.override` permission, with bounded reason codes, affected requirement/candidate scope, independent approval, no self-approval. Record immutable before/after evidence; do not hide why apparently eligible person not selected. Overrides cannot bypass non-waivable centre scope, revoked/expired WWCC or certificate blocks, duplicate identity, overlapping shift or legal exclusion; failed eligibility runs and unresolved/excluded EOI rows are also hard blocks. Those need `eligibility.override` and new approved run first; denial cases tested.
- Recheck requirement, candidate, certificate, centre scope and snapshot versions atomically at publish. Stale manager view rejected and must refresh before allocation can publish.
- Publish stages chunks of max 500 rows/60 seconds under allocation-set ID/fence;
  staged rows stay non-authoritative. Each chunk validates payload hash, row
  revisions and uniqueness into `STAGING` atomically. Complete manifest moves set to
  `READY`. Final CAS needs set `READY`, live publish lease/current fence, expected
  cycle/version/cancellation epoch, frozen inputs, approved eligibility, capability/
  requirement revisions and full-set constraints. First publication atomically
  changes cycle `FROZEN -> PUBLISHED`, version/set `-> PUBLISHED` and installs all
  current pointers. Successor needs cycle `PUBLISHED` and expected current-version
  pointer, then flips version/set pointers and marks prior version/set `SUPERSEDED`.
  Crash/cancel
  before final CAS leaves prior version authoritative. Exact replay returns existing
  result; changed replay or concurrent publisher rejects.
- Final publish transaction also writes durable seva-handoff outbox keyed by cycle/
  version/allocation-set. Idempotent consumer makes operational assignments once,
  records `PENDING`, `APPLIED`, `FAILED_RETRYABLE`, `SUPERSEDED` outcomes and
  invalidates stale handoff on successor publication. Same publish CAS atomically
  advances authoritative allocation-set fence. Every operational assignment read/
  write rejects prior set immediately and needs current handoff `APPLIED`; delay
  may block new operations but can never keep stale assignment active. Crash replays outbox;
  published allocation shows handoff failure until applied, never silently absent.
- Generate Excel as review/export artefact holding stable cycle, snapshot, EOI, sevadar, allocation references. Neutralise every formula-leading cell after removing leading Unicode whitespace/control characters (`=`, `+`, `-` or `@`), export untrusted strings as escaped text, reject formula-typed/non-string formula cells, strip macros and external links, reject DTD/entity declarations and external XML resolvers, reject unsafe workbook features on import. Malicious whitespace/control-prefix and formula-cell tests required. Workbook parsing also caps decompressed content at 100 MiB, archive entries at 10,000, parser memory at 256 MiB, with bounded isolated parsing. Excel edits return through validated import/reconciliation path; imports carry allocation-set version, frozen-input hashes, workbook hash, per-row revisions. Compare-and-swap and idempotency checks reject stale, duplicate or conflicting rows while preserving durable partial outcomes; final allocation stays authoritative in SIMS.
- Publish versioned final list and allocation. Later changes make new version, not unexplained overwrite.
- After publication, authorised tour operators allocate and record Prashad
  distribution only for sevadars in current published allocation set. Operation is
  centre/tour scoped, idempotent and audited; duplicate/concurrent distribution cannot
  issue twice. Inventory, procurement, recipes and dietary/health data are out of
  scope unless separately approved.

## User Experience

One Tour EOI workspace with five visible stages:

`Capture -> Reconcile -> Freeze -> Eligibility -> Capacity and Allocation`

Default view shows what needs attention, not raw rows:

- source health, last capture, response count, snapshot status;
- unmatched, duplicate, random-card, conflicting rows;
- bulk-safe reconciliation actions with exact selected-row preview;
- freeze approval with source/attendance hashes and criteria summary;
- eligibility explanation per person and configurable filters;
- capacity board/table showing requirement gaps and allocation conflicts;
- finalise, export, publish, supersede controls with version history.
- published-cycle Prashad view showing allocated quantity/unit, pending/distributed/
  cancelled state, distributor/time and audited correction history.

## Security and Reliability

- Google credentials stay outside local SIMS runtime; relay credentials owned and rotated by approved integration operator.
- Bundles need signature/authenticated issuer and key-rotation validation, plus authenticated encryption for PII payloads (AES-256-GCM or accepted equivalent) with unique per-message nonces, nonce-reuse rejection, key rotation, bounded per-key message/byte limits; nonce uniqueness and tamper tests required. Manual media, inbox, staging storage encrypted, secure transfer required, key access audited. Checksum verifies transfer integrity only; bundles replay-safe and bounded by cycle/source.
- Raw EOI PII is centre-scoped, encrypted and absent from QR URLs, logs and
  unprotected exports. Key/backup access and reads/exports/deletion are audited.
- Source owner/relay has retention/deletion contract and supplies deletion receipt/
  expiry evidence; missing external evidence never delays required local PII purge.
- Cycle reaches `PUBLISHED`, `CANCELLED` or `ABANDONED`. Twelve months without
  close/activity auto-abandons. Active age cap is 24 months; renewal needs reason,
  owner and <=90-day expiry, but cumulative renewals cannot pass 24 months from
  first raw collection. Holds expire and get quarterly review.
- Raw EOI retention = terminal transition +12 months. Local purge runs at deadline
  regardless of source deletion/expiry receipt. Missing receipt sets
  `SOURCE_DELETION_UNVERIFIED`, alerts owner/escalates after 30 days and retains only
  redacted compliance incident; does not keep cycle active or delay local purge.
- Retention precedence: valid legal hold pauses deletion only for named data. Without
  hold, first raw collection +24 months is absolute local limit: destroy raw/derived
  dataset keys and copies even when source receipt stays missing. Preserve only redacted
  compliance incident showing missing external evidence. Backup expiry/key erasure
  follows same deadline.
- Purge covers source bundles, inbox, staging, quarantine, raw/normalised rows,
  candidate evidence, caches, exports and backup expiry. Retained content hashes
  use dataset key destroyed at purge or stay under PII controls.
- Published allocation, eligibility result and signed audit journal are not raw EOI
  purge targets. Retain minimum redacted internal subject/allocation references,
  criteria/input hashes, decisions and audit integrity under their own approved
  operational/audit retention. Remove copied contact/free-text fields. This
  redacted operational/audit retention survives raw purge, but never preserves raw
  response PII or dataset keys. Legal hold is only exception.
- Cross-centre participation needs explicit scope matrix covering operator placement, home centre, tour site, requirement site, candidate fields, export fields. Broader access denied by default and tested separately.
- Freeze atomic and auditable. Allocation cannot publish from moving snapshot.
- Import, reconciliation, eligibility, allocation jobs resumable and idempotent; partial failures stay visible.
- Privacy tests prove centre scope, encryption/key access, export redaction, access audit, retention expiry, hold exemption, complete purge evidence.

## Acceptance Evidence

- Nightly bundle import works without direct Google access from LAN SIMS instance.
- Optional relay bundles and manual uploads use same staging/reconciliation contract.
- Management can identify exact frozen EOI/attendance slice used for cut-offs.
- Typos, random card values, shared mobiles, interstate cardless sevadars make explainable suggestions or durable unresolved rows.
- Historical attendance bulk-assignable to reviewed matches with per-row audit evidence and reversible decisions.
- Eligibility results reproduce from frozen hashes and criteria versions.
- Allocation tests prove override permission, bounded reasons, independent approval, no self-approval, atomic requirement/candidate/snapshot rechecks, identical replay idempotency, concurrent-publisher rejection.
- Ingestion tests crash before/after each staged chunk, final local CAS, outbox write,
  anchor acknowledgement and visible-pointer flip; no partial current rows/cursor.
- Allocation tests crash/cancel/replay at each staged chunk and final pointer CAS;
  prior published set stays authoritative until complete new set wins once.
- Eligibility/allocation state tests cover every legal/illegal transition,
  supersession and post-publish correction while cycle stays `PUBLISHED`.
- Lifecycle tests reject cancellation from `PUBLISHED`, terminal-state reopening,
  premature `FROZEN -> ABANDONED` before publish-window/active-cap expiry and
  tombstone-created replacement rows. Correction
  and withdrawal after freeze/publish force superseding run/version.
- Provisional attendance cannot qualify through override; only audited linking,
  fresh frozen subject-link snapshot and rerun can make it eligible.
- Retention tests prove legal-hold precedence, normal terminal +12-month purge,
  absolute first-collection +24-month erasure despite missing source receipt and
  redacted published history.
- Experience, qualifications, certificates, WWCC and prior seva affect explainable allocation checks. Retired availability and skills do not.
- Negative bundle tests reject unsigned, wrong-issuer, revoked-key, downgraded inputs. Replayed or sequence-gap-overflow bundles quarantined as non-processable with zero row effects; key rotation and explicit gap closure tested. Same-revision hash conflicts quarantine; monotonic revisions, normal gap buffering, gap fill, signed gap closure tested.
- Final allocation versioned in SIMS; Excel never the only authoritative copy.
- Prashad tests reject non-published/non-selected sevadars, non-positive quantities,
  unsupported units, unauthorised/cross-scope actors and duplicate/concurrent
  distribution; correction/reversal preserves prior evidence.

## Alternatives, Migration Impact and Open Risks

- Keep Google Form plus Excel merge: lowest immediate disruption, but no reliable frozen slice, durable reconciliation history or authoritative allocation.
- Build direct Google integration into every LAN instance: rejected as unnecessary connectivity/credential burden for local deployments.
- Recommended signed nightly bundle with optional central relay: supports offline centres, controlled near-real-time visibility, one staging contract.

Migration impact: existing Google responses, attendance merges, Excel lists need source manifests, response keys, snapshot hashes, allocation-version mapping. Open risks: delayed bundles, stale form corrections, identity ambiguity, capacity changes and certificate changes; every risk makes visible state and needs explicit rerun or override.
