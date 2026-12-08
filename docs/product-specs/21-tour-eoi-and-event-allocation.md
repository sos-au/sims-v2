# Tour EOI and Event Allocation

Status: Approved
Primary scope label: enhancement
Target phase: Before Master Tour workflow retirement
Authority: `decisions/024-tour-eoi-and-event-allocation.md`,
`decisions/028-retire-availability.md`

Approval evidence: User approved Spec 21 and Decision 024 defaults on 2026-08-02;
implementation proceeds by bounded package with separate evidence gates.
Retirement gate: Decision 028 and AV-04-13 govern legacy availability cleanup only;
accepted Tour eligibility/allocation contract remains in force. Cleanup needs
Decision 028 `Accepted` and AV-04-13 `RETIREMENT_ACTIVE`.

## Outcome

Tour management capture EOI responses, reconcile to sevadars, freeze known source
slice, apply attendance criteria, plan requirements, publish versioned seva
allocations and track Prashad allocation/distribution for selected sevadars. No
parallel error files. No Excel as source of truth.

## Implementation Status

- The live Tour EOI mirror now supports destination-based **draft** planning for
  Melbourne, Sydney and Perth: optional guest reconciliation, available local
  and visiting candidates, individual and bulk placements, and capacity from the host
  Master Tour event's demand. See the [operator workflow](../../deploy/README.md#enable-national-tour-allocation).
- Saving a draft does not assign operational seva. A separate **Allocate seva to
  event** action lets a host's Tour Coordinator or a national tour planner
  preview and confirm dated event assignments. Each allocation carries a role
  for that person and area. Sydney-hosted EOI allocations offer all operational
  seva roles; Perth offers Sevadar, Head Incharge and Second Incharge. Melbourne
  offers those three plus Third IC and Secondary Sevadar.
  Guests remain on
  the event roster; eligible local profiles also get date-bounded operational
  seva. This additive action does not declare final eligibility, replace an
  existing roster or notify participants.
- The signed-bundle/frozen-cycle path, formal attendance eligibility run and
  versioned allocation publication are distinct from this live-mirror workflow.
- Specified, not implemented: Prashad allocation/distribution against published tour
  allocation.
- Visitors can be placed against their own EOI without a SIMS record. A
  verified interstate EOI with no local match is not the same as an ambiguous
  match or an initials mismatch. Only linked sevadars have SIMS history.
- For Melbourne-hosted EOI allocation, sevadar and person statuses do not
  disqualify an already matched applicant. Identity, centre, EOI access and
  availability checks still apply. A non-active profile may be placed on the
  event roster without reactivation or creation of operational seva.
- A verified Sydney-form EOI with no local candidate can qualify for Sydney
  allocation by a unique exact legacy ID or full card and matching initials at
  another home centre. The usual availability, access and active-profile rules
  still apply. This does not extend to Sydney Regional or to guest matching.
- Guest links can be reviewed and undone; a frozen, reproducible eligibility
  decision at tour cut-off is still outside the draft board.

## Scope

- Recurring Master Tour cycle, EOI open/close lifecycle.
- Manual nightly bundle import, optional signed near-real-time relay.
- Immutable raw EOI rows, source revisions, frozen snapshots.
- Card-ID, external-ID, name, email, mobile, cardless/interstate reconciliation.
- Bulk-reviewed matching, per-row decisions, reversals.
- Attendance eligibility criteria by dates, days, sessions, hours, source, confidence.
- Experience, qualifications, WWCC/other certificates, prior tour seva and event
  capacity requirements. Retired availability and skills are not criteria.
- Versioned final candidate list, requirements, allocations, Excel artefacts.
- Prashad quantity/unit allocation and distribution status for selected sevadars.

## Invariants

- Moving form responses never final eligibility input.
- EOI and attendance snapshots frozen, hashed, recorded before analysis.
- Eligibility also freeze attendance subject-link revision/hash used to map provisional or linked attendance. Later promotion force new eligibility run.
- Random or malformed card values not identity keys.
- First name + mobile not identity key.
- Ambiguous matches stay reviewable. Bulk matching need explicit selection + explainable evidence.
- Eligibility runs reproducible from snapshot hashes, criteria version, immutable evaluator version/hash, attendance subject-link state.
- Allocation conflicts, capacity gaps and certificate failures visible before publication.
- Excel = import/export artefact, not independent authority.
- Late source corrections supersede snapshot, need explicit rerun.
- Prashad distribution references current published tour version/allocation and a
  selected sevadar. One active allocation per version/sevadar; duplicate/concurrent
  distribution is idempotent and cannot issue twice.
- Prashad corrections/reversals retain original quantity, state, actor and timestamp.
  No inventory, procurement, recipe or dietary/health record scope.
- For **final, frozen eligibility** (not the live draft board), only current,
  non-superseded `MATCHED` EOI rows enter eligibility. `UNMATCHED`,
  `NEEDS_INFORMATION`, `NOT_A_MATCH`, `REJECTED`, `INVALID`, `DUPLICATE` rows
  excluded and reported.
- Bulk matching capped 5,000 rows/10 MiB, 10-minute fenced job lease. Chunks max 250 rows/2 MiB/60 seconds per transaction, durable per-row outcomes.
- Candidate generation returns max 50 candidates per row. Workbook imports capped 10,000 rows/25 MiB/10 minutes. Allocation publication capped 10,000 rows per operation, chunks max 500 rows/60 seconds per transaction, 15-minute fenced job lease. Stay bounded by configured cycle headcount.
- Signed-bundle ingestion capped 10,000 responses/25 MiB/10 minutes, ordered chunks max 250 rows. Eligibility, capacity analysis, exports capped 10,000 rows/25 MiB/10 minutes, 15-minute leases, durable checkpoints.

## UX

- One workspace: Capture, Reconcile, Freeze, Eligibility, Capacity, Allocation.
- Source-health panel: last capture, source revision, response count, hash, whether data live / pending freeze / frozen.
- Reconciliation queue: raw values, normalised values, candidate reasons, conflicts, random-card warnings, bulk-safe actions.
- Freeze dialog: EOI/attendance counts, timestamps, hashes, criteria before approval.
- Eligibility view explain every included/excluded event and threshold result.
- Allocation view: required vs available headcount, certificates, prior seva and override reasons.
- Finalise/publish create new version, keep prior versions.
- Published-cycle Prashad view records allocation, pending/distributed/cancelled state,
  actor/time and correction history.

## Acceptance

- [ ] LAN deployment ingest signed bundle transferred manually at night without
  Google access. Manual transport never permit unsigned content.
- [ ] Optional relay and manual upload use identical staging and reconciliation
  semantics.
- [ ] Bundle and reconciliation limits explicit. Ordered chunking, resumable
  progress, no unbounded transaction or payload.
- [ ] Unsigned, wrong-issuer, revoked-key, downgraded bundles rejected before
  staging or row processing. Replayed and sequence-gap-overflow bundles
  quarantined as non-processable, zero row effects.
- [ ] Duplicate headers, unsupported algorithms, unknown keys, mismatched
  organisation/site/cycle destinations rejected or quarantined before staging,
  zero row effects.
- [ ] Sequence gaps buffer within limits, overflow quarantines, signed
  source-owner closure records `INCOMPLETE` snapshot, incomplete snapshots cannot
  feed normal eligibility or publication.
- [ ] Candidate, bulk-matching, workbook-import, allocation limits explicit.
  Chunk/retry keys and partial outcomes prevent duplicate work.
- [ ] Each matching/import/allocation job tests lease expiry, higher-fence takeover,
  cancellation before/after chunk CAS, exact replay, changed-payload rejection and
  whole-chunk rollback on conflict.
- [ ] Final analysis identifies exact EOI and attendance snapshot hashes.
- [ ] Hash tests prove RFC 8785 canonical UTF-8 serialisation, stored algorithm /
  version metadata, changed-input detection, tamper rejection for snapshot and
  result manifests.
- [ ] Freeze rejects stale writer epochs and concurrent publishers via lease,
  compare-and-swap, idempotency checks. Duplicate/concurrent attempts produce one
  authoritative result.
- [ ] `FREEZE_FAILED` keeps failed evidence, retries under fresh epoch, cannot
  feed eligibility or publication.
- [ ] EOI state tests reject illegal transitions, prove correction CAS and
  supersession, audit `MATCHED` reversal, mark affected published allocations
  with immutable `REPUBLISH_REQUIRED` impact while prior `PUBLISHED` set remains
  current until replacement pointer CAS.
- [ ] Match reversal needs `eoi.match.revise`, centre/cycle scope, independent
  approval. `tour.manage` alone denied.
- [ ] Cancellation needs `tour.cancel`, current-cycle CAS, independent approval,
  bounded reason, audit. Only `DRAFT`, `OPEN`, `FREEZE_REQUESTED`, `FROZEN` may
  cancel. `PUBLISHED` and terminal states reject cancellation.
- [ ] Signed correction creates higher `RECEIVED` revision. Signed tombstone
  creates `WITHDRAWN` only. Neither mutates frozen input. Both force superseding
  run/version.
- [ ] Typos, random values, shared mobiles, cardless interstate responses stay
  durable and reviewable, not vanish into external error CSV.
- [ ] One active `MATCHED` row per sevadar/cycle enforced. Duplicate
  consolidation needs audited decision, source-row CAS, publish-time tests. Bulk
  multi-row assignment rejects duplicates unless it explicitly consolidates all
  but one row to audited `DUPLICATE`.
- [ ] Historical attendance bulk-assignable to reviewed sevadar matches with
  per-row decisions, operation ID, centre/scope, revision CAS, conflict handling,
  audited reversal.
- [ ] Eligibility criteria reproduce from frozen inputs and versioned rules using
  table-driven cases for UTC/DST conversion, exclusive close boundaries, late,
  reversed, duplicate, missing-timestamp events.
- [ ] Replay records evaluator version/hash, reproduces identical results from
  same frozen inputs, including attendance-percentage denominator and partial
  session cases.
- [ ] Table-driven eligibility tests cross capture provenance `CARD_SCAN`,
  `MANUAL_ENTRY`, `IMPORT`, legacy `UNKNOWN` with permanent/temporary subject,
  linked/unlinked identity and assurance states. Also cover confidence
  `HIGH`/`MEDIUM`/`LOW`/`UNKNOWN`, corrected/reversed events, missing confidence.
- [ ] Unknown/unlinked provisional attendance cannot qualify via override.
  Audited subject linking, new frozen subject-link snapshot, rerun required.
- [ ] Eligibility overrides need `eligibility.override`, bounded reasons,
  independent approval, current-input CAS, new reproducible run.
- [ ] Eligibility negative tests exclude unresolved, rejected, invalid, duplicate,
  superseded EOI rows, keeping explainable exclusion evidence.
- [ ] Eligibility records EOI, attendance, subject-link snapshot hashes. Later
  identity promotion cannot silently change existing result.
- [ ] Eligibility records capability snapshot and independent hashes for experience,
  qualifications, certificate/WWCC status and expiry, prior-seva
  evidence, each source revision. Later edits force new run. Availability is retired
  and cannot appear in capability snapshot.
- [ ] Capacity and allocation checks cover experience, qualifications, certificates/WWCC,
  prior seva and headcount. Availability is not an input.
- [ ] Allocation override tests prove `allocation.override`, independent approval,
  no self-approval, bounded reasons, scope checks, immutable before/after
  evidence.
- [ ] Excel export/import keeps stable references, rejects stale/conflicting edits
  using allocation version, frozen-input hashes, workbook hash, per-row CAS,
  idempotency, durable partial outcomes.
- [ ] Excel export/import neutralises formula-leading strings, rejects formula
  cells, strips macros/external links, passes malicious whitespace/control-prefix
  cases.
- [ ] Workbook import allow-lists only required worksheets, shared strings, styles,
  metadata. Rejects macros, formulas, links, external relationships, OLE/
  ActiveX/DDE, embedded objects, custom XML, unsupported parts.
- [ ] Workbook parsing rejects archive bombs above 100 MiB decompressed, 10,000
  entries or 256 MiB parser memory, with bounded isolated parsing.
- [ ] Privacy evidence proves centre scope, encryption/key access, export
  redaction, access audit, log/QR/unprotected-export denial, retention expiry,
  12-month abandonment, 24-month active limit, 90-day renewal, approved holds,
  backup key erasure, complete purge across source, staging, quarantine, derived,
  export and backup copies. Authenticated-encryption evidence covers unique
  nonces, nonce-reuse rejection, key rotation, per-key limits, tamper detection.
- [ ] Raw name, email, mobile, card, free-text EOI fields denied without
  `sensitive.read`, including reconciliation views, logs, QR URLs, exports.
- [ ] Purge/redaction evidence covers application audit rows and separate signed
  append-only audit journal without deleting required integrity checkpoints.
- [ ] Cycle terminalises on schedule. Local terminal +12-month purge runs regardless
  of source-owner receipt. Missing evidence produces `SOURCE_DELETION_UNVERIFIED`,
  alerts owner and keeps only redacted incident. Without legal hold, first raw
  collection +24 months remains absolute local limit.
- [ ] Tour-to-seva handoff passes cross-module CAS, immutable handoff ID,
  transactional outbox publication, idempotent consumer/retry/recovery,
  `PENDING`/`APPLIED`/`FAILED_RETRYABLE`/`SUPERSEDED` visibility, successor
  invalidation and no-duplicate-assignment tests across every crash boundary.
- [ ] Restored databases need exact bidirectional source-sequence/hash equality
  with protected anchor. Behind, ahead, divergent or unverifiable state fails
  closed before accepting new bundles.
- [ ] Published list/allocation versioned and authoritative in SIMS.
- [ ] Only sevadars in current published allocation receive Prashad allocation;
  non-selected, stale-version and cross-scope attempts fail.
- [ ] Quantity must be positive and unit approved. Distribution records authorised
  actor/time, is replay-safe under duplicate/concurrent requests and preserves
  correction/reversal history.
- [ ] Cross-centre participation uses approved scope matrix for operator,
  home-centre, tour-site, requirement, candidate, export visibility.
- [ ] Versioned scope-matrix fixture proves allowed and denied operator, home
  centre, tour-site, requirement, candidate-field, export-field cases.

## Plan

1. Define tour cycle, source, snapshot, EOI row, reconciliation contracts.
2. Add manual bundle import and optional relay delivery contract.
3. Add matching queue, candidate scoring, bulk assignment, reversal workflow.
4. Add snapshot freeze and attendance eligibility run with explainable results.
5. Add requirements/capacity model and allocation workspace.
6. Add versioned Excel review/export and conflict-safe import.
7. Add post-publication Prashad allocation/distribution workflow.
8. Rehearse cut-off, late correction, duplicate, partial import, Prashad replay/
   correction and rollback paths.
