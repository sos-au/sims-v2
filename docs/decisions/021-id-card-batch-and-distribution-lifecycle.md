# Decision 021: ID-Card Batch and Distribution Lifecycle

Status: Review
Date: 2026-07-27
Owner: Lead developer
Approvers: Product, Centre Operations, Security, QA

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
  state, exception reason and generated artefact reference. Items remain visible
  for retry and reconciliation.
- `id_card_batch_output`: immutable preview/final PDF or XLSX artefact, revision,
  input snapshot/hash, template version, checksum and generation outcome. Output
  generation is not physical print confirmation.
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
- `id_card_batch`: UUIDv7 primary key, `centre_id`, status, template version,
  output format, selection snapshot/hash, created/approved/rendered timestamps,
  actor IDs, item counts, warning counts and output checksum.
- `id_card_batch_item`: batch/card foreign keys, bounded print order, validation
  state, output state, exclusion/failure reason and artefact ID. Unique on
  `(batch_id, card_id)`.
- `id_card_batch_output`: batch foreign key, revision, artefact ID, output kind,
  generation status, render operation key, template/data hashes and checksum.
  The operation key and input hash are atomically unique per batch/request;
  existing outputs are immutable and lost-response retries return the original
  result rather than create a duplicate revision.
- `id_card_print_attempt`: output/item foreign keys, attempt number, idempotency
  key scoped to one output/item request, explicit `SUCCESS`, `PARTIAL`, `FAILED`
  or `NOT_PRINTED` result, actor, reason and trusted timestamp. One key produces
  one result; a reused key with a different payload is a conflict.
- `id_card_event`: card/batch foreign keys, event type, actor/source, reason,
  occurred-at timestamp and redacted evidence reference. Events are append-only.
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
  item results; never return unrestricted profile fields.
- `POST /api/v1/id-card-batches/{batch_id}/render`: render one approved template
  and format; return artefact metadata, checksum and item outcomes. This does not
  mark cards physically printed or remove them from the batch. The request carries
  an operation key and input hash; lost responses replay the original result.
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

Initial batch size is capped at 500 cards, with 15 cards required in acceptance
tests. Pagination, output rows and manifest entries are bounded explicitly.

## Operator Workflow

1. Select eligible profiles through filters or explicit selection.
2. Run preflight: active profile, duplicate active card, photo/headshot, required
   documents, card code, QR state and template fields.
3. Review one batch with warnings and exclusions; no per-profile navigation.
4. Freeze snapshot and create batch/item rows atomically.
5. Generate preview, then final BADGY XLSX or A4 PDF output with checksum. Keep
   every output revision downloadable from the batch.
6. Leave card/item print state unchanged after rendering or downloading. Physical
   printing cannot be inferred from file generation.
7. If the operator confirms a physical print result, record success, partial
   failure or failure explicitly against the output/item. Failed items remain
   selectable; no delete-and-reverse loop is required.
8. Reprint selected failed items as a new output revision linked to the same batch
   and event history. A physically damaged printed card follows replacement
   workflow: create a new card/QR credential, revoke or void the old one, then
   render the replacement; it is not a simple retry of the old card.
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

- Fifteen cards can be selected, validated, printed and reconciled from one batch.
- Missing photo/template/card data produces item-level warnings before printing.
- Generating or downloading output does not hide rows or mutate card print state.
- A failed print can be retried for selected items without deleting records or
  reversing ten separate per-card flags.
- Partial printer failure does not duplicate successful cards.
- Replaying print-result or manifest requests does not duplicate attempts or
  handover events.
- Replaying a render operation with the same key and input hash returns the same
  output; changing the payload under that key is rejected.
- Pre-print output failure and post-print physical damage follow different
  retry/replacement paths.
- Distributor without SIMS access can complete a controlled manifest workflow.
- Batch, item, card and distribution history is auditable and idempotent.
- Only one active card exists per profile unless an approved exception is recorded.
