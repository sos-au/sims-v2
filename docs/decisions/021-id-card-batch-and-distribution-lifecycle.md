# Decision 021: ID-Card Batch and Distribution Lifecycle

Status: Accepted
Date: 2026-07-27
Owner: Lead developer
Approvers: Product, Centre Operations, Security, QA
Related: Decision 013; Decision 027 (Accepted enhancement)
Amended by: Decision 027 (Accepted 2026-08-08)
Superseded in part by: Decision 040 (2026-11-08)
Approval evidence: User approved on 2026-07-31, including placeholder and BADGY
package clarifications below.

Temporary implementation exception (2026-08-10):
`BADGY_PACKAGE_PASSWORD_ENABLED` defaults to `false` pending security and
operations review. While disabled, Badgy packages must remain within approved
access-controlled transfer only. This does not approve unprotected external or
offline distribution; review must set the flag to `true` or replace this policy
before that use.

## Decision Requested

Replace per-profile ID-card print/distribution edits with a batch-first workflow
that supports operators, printers and distributors who do not have SIMS access.

## Current v1 Evidence

V1 has a basic `Sevadar_IDCard` record with print/distribution booleans, card
number, dates, handover fields and comments. Its pending-print action already
selects multiple sevadars, locks rows, skips missing photos/already printed cards
and generates one PDF. The workflow is painful: PDF generation automatically
creates a print record, hides the row from later print selection and requires
manual reversal of every row when a printer or paper error requires reprinting.
That auto-commit is a v1 defect, not behaviour to preserve.

## Proposed Model

- `id_card`: one physical-card lifecycle linked to a sevadar/profile, preserved
  display card code, QR-token reference, issue/expiry state and current status.
- `id_card_batch`: centre, batch number, selection criteria/snapshot, template,
  output format, creator, approval, counts, artefact checksum and lifecycle.
- `id_card_batch_item`: batch/card link, print order, validation outcome, output
  state and exception reason. Items remain visible for retry and reconciliation.
- `id_card_batch_item_output`: immutable item-to-output link containing batch item,
  output revision, logical generation ID, item outcome and optional artefact
  reference. Link rows are append-only: retries insert new links and cannot update
  or delete prior item/output history.
- `id_card_batch_output`: immutable preview/final PDF or XLSX artefact, revision,
  input snapshot/hash, template version, policy classification, retention class and
  expiry, legal-hold reference, generated_by, timezone-aware UTC `generated_at`,
  logical generation ID, checksum and generation outcome. Output generation is not
  physical print confirmation.
- `id_card_print_attempt`: explicit physical-print result for one output/item,
  attempt number, idempotency key, actor, outcome, failure reason and timestamp.
  It is created only when an operator records a printer result.
- `id_card_event`: append-only issue, print, reprint, void, revoke, handover,
  return and replacement history.
- `distribution_manifest`: bounded handover list with batch checksum, card
  display code, minimum recipient identity, handover code/signature fields and
  external distributor details.

## First Schema Slice

- `id_card`: UUIDv7 primary key, `centre_id`, `sevadar_id`, immutable legacy card
  code, current state, issue/expiry dates and current QR-token reference. Card
  validity is derived from state; no independently mutable `active` flag may
  diverge from `REVOKED`, `EXPIRED`, `REPLACED` or `VOID`.
  **Implemented (Plan 08 Package 2a / migration `0066_id_card_register`).**
- `id_card_batch`: UUIDv7 primary key, `centre_id`, status, template version,
  output format, selection snapshot/hash, created/approved/rendered timestamps,
  actor IDs, item counts, warning counts and output checksum.
- `id_card_batch_item`: batch/card foreign keys, bounded print order, validation
  state, output state and exclusion/failure reason. Unique on `(batch_id, card_id)`.
- `id_card_batch_item_output`: batch-item/output foreign keys, logical generation
  ID, item outcome, optional artefact ID and immutable evidence reference. Unique on
  `(batch_item_id, output_id)`. Rows are append-only and immutable.
- `id_card_batch_output`: batch foreign key, nullable revision, artefact ID, output kind,
  generation status, render operation key, template/data hashes, non-null policy
  classification, policy version, retention class, `retention_expires_at`, legal-hold
  reference, `generated_by`,
  `generated_at`, logical generation ID, effective centre/timezone/locale context
  ID/version/hash, immutable input snapshot ID, server-computed `input_hash`, operation
  key, `supersedes_output_id` and
  checksum. Revision and `supersedes_output_id` are
  nullable for streamed output; persisted output requires revision. `artefact_id`
  and `retention_expires_at` are nullable for streamed output or failed generation;
  successful persisted output requires both. Streamed output requires a bounded
  timezone-aware UTC `stream_expires_at`; persisted output has null
  `stream_expires_at`. A logical generation ID is always present and unique per
  render operation. `retention_expires_at`, `stream_expires_at` and `generated_at`
  are timezone-aware UTC values with an explicit `+00:00` offset. Persisted expiry
  satisfies `generated_at < retention_expires_at <= generated_at + approved
  retention_ttl`; stream expiry satisfies the equivalent `stream_ttl` bound.
  Streamed output requires `TRANSIENT`, null revision/supersession/artefact/retention
  expiry; failed generation has `OUTPUT_FAILED`, null revision/artefact/expiry/
  checksum/`stream_expires_at` and a failure evidence reference. Failed rows are
  non-output attempts, not persisted output revisions. Any partial bytes enter
  bounded, idempotent quarantine cleanup for every uncommitted object with a locator,
  state, deadline, terminal cleanup result and audit evidence before that state is
  committed. Successful streamed or persisted output requires a
  checksum; successful persisted output additionally requires a non-null
  artefact/expiry, and revisions after the first require
  `supersedes_output_id`. Legal holds are separate mutable hold metadata with
  append-only events, not part of the immutable output payload.
  The operation key is unique within a batch and the server-computed input hash is
  atomically bound to it. The server hashes versioned canonical render-request bytes
  covering input snapshot, context ID/version/hash, template/assets, output kind and
  format; client-supplied hash mismatch or same-key request mismatch is rejected.
  Existing outputs are immutable. The same operation key and input hash replay the
  existing state without minting a generation ID. Lost-response retries return the
  original persisted artefact/link while valid; after expiry they return an explicit
  expired state. A fresh operation key mints a new generation ID: stream-mode
  output may use a policy-approved deterministic re-stream while within
  `stream_expires_at`; after expiry it must mint a new expiry or return explicit
  rejection. Expired persisted `TRANSIENT` or `RECORD` output regenerates as a new
  persisted revision, never a stale link.
  Deterministic re-stream requires the immutable input snapshot, context version and
  template/assets referenced by the generation; if any required snapshot is absent,
  re-stream is rejected rather than rebuilt from moving source data.
  Fresh generation/reprint and same-key replay/re-stream operations are bounded by
  policy for attempts, render bytes, render time and request rate; a fresh key cannot
  extend a stream beyond its approved expiry without a new audited generation.
- `id_card_print_attempt`: output/item foreign keys, attempt number, idempotency
  key scoped to one output/item request, explicit `SUCCESS`, `PARTIAL`, `FAILED`
  or `NOT_PRINTED` result, actor, reason and trusted timestamp. One key produces
  one result; a reused key with a different payload is a conflict.
- `id_card_event`: card/batch foreign keys, event type, actor/source, reason,
  occurred-at timestamp and redacted evidence reference. Events are append-only.
  **Implemented with Package 2a (`batch_id` nullable for later batch packages).**
- `distribution_manifest`: batch foreign key, version, checksum, export/import
  status, distributor details, attestation status and bounded exception summary.

Foreign keys and centre checks must prevent cross-centre card/batch links. Batch
items and print attempts must be idempotent on retry; rendered artefacts must
never overwrite an existing successful output. Revalidation at batch creation
must reject a changed profile/card/template snapshot rather than print stale data.

## First API Slice

All request bodies use Pydantic models and all mutations require centre-scoped
authorisation.

- `POST /api/v1/id-card-batches/preflight`: validate an explicit selection or
  bounded filter and return eligible, excluded and warning items without writes.
- `POST /api/v1/id-card-batches`: freeze the reviewed selection and create the
  batch/items using an idempotency key.
- `GET /api/v1/id-card-batches/{batch_id}`: return batch summary and paginated
  item results with append-only output-attempt links; never return unrestricted
  profile fields.
- `POST /api/v1/id-card-batches/{batch_id}/render`: render one approved template
  and format; return a logical generation ID, checksum, optional artefact metadata
  and item outcomes. This does not mark cards physically printed or remove them
  from the batch. The request carries an operation key and input hash; lost
  responses replay the original result or explicit expired state; a fresh operation
  key is required for reprint/regeneration.
- `POST /api/v1/id-card-batches/{batch_id}/print-result`: record explicit physical
  print outcomes per selected item using an output/item-scoped idempotency key;
  support partial and failed results without changing successful items.
- `POST /api/v1/id-card-batches/{batch_id}/manifest`: export a bounded
  distribution manifest without QR secrets.
- `POST /api/v1/id-card-batches/{batch_id}/reconcile`: import a validated
  manifest and create handover events in one transaction. Replays return the
  existing result and cannot append duplicate events. A request key and payload
  hash reject conflicting replays; per-card conflicts are quarantined without
  losing successful handovers.

Initial batch size is capped at 500 cards. Fifteen cards is acceptance-test size,
not an operator limit: it proves one batch can complete a meaningful multi-card
selection, validation, print and reconciliation flow. Pagination, output rows and
manifest entries are bounded explicitly.

## Missing-Photo Placeholder Policy

- A missing headshot remains a preflight warning and excludes the item by default.
- A Centre Admin may self-approve a placeholder for an urgent batch item through
  the `id_cards.placeholder_photo.approve` permission. Approval is centre-scoped,
  requires a reason and is recorded on the batch item and generated-output snapshot.
  National Admin inherits this permission. Coordinator and Viewer must not approve
  or select a placeholder.
- Placeholder selection uses the recorded member gender only: `M` uses approved
  male artwork and `F` uses approved female artwork. Missing, `O` or `U` uses
  approved neutral artwork. The system must not infer or change gender for printing.
- Placeholder artwork is a versioned, centrally owned template asset. It is never
  stored as a member photo, never overwrites `member.photo_file_id` and never
  suppresses the profile's missing-photo warning.
- The rendered item and manifest record `PHOTO`, `PLACEHOLDER_MALE`,
  `PLACEHOLDER_FEMALE` or `PLACEHOLDER_NEUTRAL` as photo source. Placeholder use
  requires an explicit warning in preflight, preview and output history.

## BADGY Workstation Package

- Final BADGY output is one protected ZIP per batch revision. It contains only
  selected card image derivatives and `badgy-import.xlsx`. ZIP uses an
  operator-delivered password and must not expose server media paths, storage
  keys or unrelated profiles.
- Each approved template defines a fixed local extraction root, initially
  `C:\SIMS-CardPrint`. The XLSX `Image1` values use
  `C:\SIMS-CardPrint\<batch-id>\images\<item-id>.jpg`; operators extract the ZIP
  to that exact folder, then import the XLSX into BADGY without per-row edits.
- Archive names are package-local and deterministic. The top-level folder uses the
  display batch number plus output revision, for example
  `MEL-ID-20260731-001-R01`. Image files use zero-padded print order and the
  immutable display card code, for example `images\0001_30001.jpg`. The XLSX
  `Image1` value is therefore
  `C:\SIMS-CardPrint\MEL-ID-20260731-001-R01\images\0001_30001.jpg`.
  Print order is four digits, unique within an output revision, and supports the
  500-card batch limit. Card code characters are restricted to an approved
  filesystem-safe allowlist. Member names, UUIDs, blob locators, server paths and
  source filenames must not appear in export filenames.
- Server-side batch/output audit metadata binds each export filename to its
  immutable batch item, card display code, image checksum and photo source. A
  selected reprint creates a new output revision directory; it never overwrites
  an earlier archive or image.
- The system validates the configured root as an absolute local path and includes
  it in the immutable template/output snapshot. Different workstations require a
  separately approved template configuration; an arbitrary client-supplied path is
  not accepted.
- The archive replaces continuous server-media replication. It is an immutable,
  retention-bounded generated output with an input hash, checksum, download audit
  and cleanup/hold handling. A printer operator without SIMS receives only the
  selected package through approved local transfer.

## Operator Workflow

1. Select eligible profiles through filters or explicit selection. Default print
   eligibility is sevadars with **no live** physical register card. A lost or
   damaged card must be revoked, voided or replaced on the register before the
   sevadar reappears in the print filter; generating output never silently clears
   a live card.
2. Run preflight: active profile, duplicate active card, photo/headshot, required
   documents, card code, QR state and template fields.
3. Review one batch with warnings and exclusions; no per-profile navigation.
4. Freeze snapshot and create batch/item rows atomically.
5. Generate preview, then download in one of two formats sharing the same snapshot
   and card base data:
   - **Paper Print (PDF)** — A4 multi-card fold-and-sleeve PDF (legacy layout
     evidence: `sims` branch `idcard-generation`).
   - **Badgy Print (XLSX)** — Decision 021 BADGY workstation ZIP containing
     `badgy-import.xlsx` plus selected image derivatives (sample column evidence:
     `Text1,Text2,Image1,Barcode1,Text3,Text5,Text4`). Keep
   every persisted output revision downloadable from the batch while within its
   approved retention/hold policy; stream-mode output is re-streamable through its
   logical generation ID only until `stream_expires_at`. Expired bytes are cleaned
   without rewriting history.
6. Leave card/item print state unchanged after rendering or downloading. Physical
   printing cannot be inferred from file generation.
7. If the operator confirms a physical print result, record success, partial
   failure or failure explicitly against the output/item. Failed items remain
   selectable; no delete-and-reverse loop is required.
8. Reprint selected failed items as a new persisted output revision when output is
   persisted, including persisted `TRANSIENT`; stream-mode output creates a new
   logical generation only. Both link to the same batch and event history. A
   physically damaged printed card follows
   replacement workflow: create a new card/QR credential, revoke or void the old
   one, then render the replacement; it is not a simple retry of the old card.
9. Treat a pre-print output failure as retryable without changing card validity.
   Treat post-print physical damage as replacement: revoke/void the old card and
   QR credential before activating its replacement, with no overlapping active
   credentials. Replacement uses an operation key, row locking and a race test.

## Distribution Without SIMS Access

- Generate a printable/exportable distribution manifest for the physical batch.
- Distributor records handover on paper or approved offline form using the batch
  and per-card handover code; no shared SIMS account is created. Codes are opaque,
  centre-scoped, manifest-version-scoped, expiring and single-use.
- A SIMS operator later imports or enters the manifest in one batch action,
  recording distributor name, method, claimed time, exceptions and evidence.
- Imported handover is labelled externally attested/unverified unless a future
  constrained authenticated handover flow is approved.
- Optional future flow: a single-purpose, short-lived batch link showing only
  selected cards and collecting constrained acknowledgement; never expose broad
  profile search or reusable credentials.

## Statuses

Use explicit transitions rather than booleans:

Output: `DRAFT -> READY`; then `READY -> OUTPUT_GENERATED | OUTPUT_FAILED`, and
`OUTPUT_GENERATED -> OUTPUT_PARTIAL` when only some selected items render.

Output revisions are immutable and linked by supersession. Retention cleanup may
remove expired output bytes only after policy and legal-hold checks; batch metadata,
checksums and required audit evidence remain according to their own retention.

Physical result: `OUTPUT_GENERATED | OUTPUT_PARTIAL -> PRINT_CONFIRMED | PRINT_PARTIAL | PRINT_FAILED`

Partial output also permits item-level physical results:
`OUTPUT_PARTIAL -> PRINT_PARTIAL | PRINT_FAILED`.

Retry: `OUTPUT_FAILED | OUTPUT_PARTIAL | PRINT_PARTIAL | PRINT_FAILED -> OUTPUT_GENERATED`

Distribution: `PRINT_CONFIRMED -> DISTRIBUTION_PENDING -> CLOSED`; unresolved
`NOT_PRINTED`, excluded or failed items may close only as `CLOSED_WITH_EXCEPTIONS`
and cannot enter distribution until explicitly resolved. `CLOSED_WITH_EXCEPTIONS`
is terminal for the batch but does not activate or distribute unresolved cards.

Card: `DRAFT -> READY -> PRINTED -> DISTRIBUTION_PENDING -> ACTIVE`

For partial/failed results, successful items transition to `PRINTED`; failed
items remain `READY` or become `PRINT_FAILED` and are retryable. Post-print damage
transitions the existing card `ACTIVE -> REVOKED | VOID`, then creates a linked
replacement card whose QR credential is activated only after the old credential is
closed. A completed replacement transition may mark the old card `REPLACED` after
the new card exists; `REPLACED` is terminal and never valid for check-in.

`PRINTED` is only an explicit operator confirmation, never a side effect of PDF
or XLSX generation. `OUTPUT_PARTIAL` means rendering excluded or failed selected
items; `PRINT_PARTIAL` means physical printing succeeded only for some items.
Successful items remain closed while failed items return to output generation only
through selected retry. `PRINT_FAILED` also returns through selected retry.
`OUTPUT_FAILED` records a render failure before any physical print result and
returns through the same selected retry path.
`NOT_PRINTED` means the operator confirms no physical print occurred; the output
attempt is terminal, but the item remains retryable in `READY` state. A batch may
be distribution-eligible only when every item is successfully printed or has an
approved explicit exception.
`PRINT_CONFIRMED` requires item-level results and a closure rule for every
excluded or failed item.

Exceptional states include `PRINT_FAILED`, `DAMAGED`, `REVOKED`, `REPLACED`,
`EXPIRED`, `RETURNED` and `VOID`. Every transition records actor/source/reason.

## Acceptance Evidence

- Fifteen cards can be selected, validated, printed and reconciled from one batch;
  batches accept up to 500 cards.
- Missing photo/template/card data produces item-level warnings before printing.
- Placeholder use remains excluded by default; a Centre Admin can self-approve an
  auditable male, female or neutral placeholder without changing profile media.
- A BADGY ZIP extracts to its configured local root and imports without server
  media access, shared-folder synchronisation or per-row path edits.
- Generating or downloading output does not hide rows or mutate card print state.
- A failed print can be retried for selected items without deleting records or
  reversing ten separate per-card flags.
- Partial printer failure does not duplicate successful cards.
- Replaying print-result or manifest requests does not duplicate attempts or
  handover events.
- Replaying a valid persisted render operation with the same key and input hash
  returns the same output; a valid stream-mode operation may re-stream until
  `stream_expires_at`; an expired operation returns explicit expiry state. Changing
  the payload under that key is rejected.
- Pre-print output failure and post-print physical damage follow different
  retry/replacement paths.
- Distributor without SIMS access can complete a controlled manifest workflow.
- Batch, item, card and distribution history is auditable and idempotent.
- Only one active card exists per profile unless an approved exception is recorded.
