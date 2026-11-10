# Documents, Certificates and ID Cards

Status: Approved
Primary scope label: parity/security
Target phase: v1 parity
Approval evidence: User approved Spec 05 to proceed on 2026-07-31, including
Decision 021 batch, placeholder and BADGY workstation-package clarifications.

## Outcome

Operators can upload, validate, view, replace, expire, print and retire
profile-related documents and ID cards without orphaned files or unauthorised
access.

## Implementation Status

- Implemented today: generic file metadata, server-generated UUID keys, member
  photo normalisation, sevadar document upload and local/Azure storage seams.
- Legacy evidence supplied by product owner: partial A4 mail-merge PDF output
  with known UX issues.
- Implemented today: authenticated centre-scoped access for member profile-photo
  files and sevadar documents.
- Implemented today (Plan 08 Package 2a / Decision 021 first schema slice, changed by
  Decision 040): physical ID-card register (`id_card` + `id_card_event`) with status
  changes and handover; centre-scoped register UI and the sevadar ID and QR section
  (PAR-014). Validity is derived from status (one live card per sevadar via
  `active_key`); `PRINTED` is an explicit operator action. The manual issue step and
  the replace route are gone: Decision 040 below is implemented.
- Implemented today (Plan 08 Package 2b-paper / PAR-015): **Paper Print (PDF)** —
  A4 multi-card output uses approved centre-scoped templates, the canonical 4:5
  headshot derivative, opaque QR data, centre return address and configurable
  SOS label. Render uses each sevadar's current card row (a QR code is issued only
  when the card has none), streams the PDF, records `id_card_batch` / items +
  checksum, and does **not** mark `PRINTED`. UI: the ID Cards screen (`/id-cards`);
  template versions use centre-scoped
  `GET/POST /id-cards/templates` plus separate approval.
  Migration `0067_id_card_paper_print` plus template migration `0087`.
- Implemented today (Plan 08 Package 2b-badgy / PAR-015): **Badgy Print (XLSX)**
  workstation ZIP contains the approved sample columns, package-local photo
  derivatives, checksum manifest and extraction instructions. The archive binds
  each image to its batch item and template version; `Image1` never contains a
  server media path. Paper and Badgy can reuse one persisted batch snapshot.
  UI: the ID Cards screen (`/id-cards`).
- Still specified but not implemented: explicit print-result attempts,
  distribution manifests, and dual-format shared preflight polish (follow-on
  remainder of PAR-015 / Package 2b):
  - Sample columns `Text1`, `Text2`, `Image1`, `Barcode1`, `Text3`, `Text5`,
    `Text4` (evidence: `20260414_cards-to-be-printed_07-reprint.xlsx`). Map
    `Image1` to Decision 021 package-local paths, not legacy UNC paths.
  A lost or damaged card gets a new card through "Reset QR code" or "Issue new
  card" (Decision 040).
- PVC attendance gates, request queues, temporary-card fulfilment and calibrated
  duplex/A3 profiles are **not** Spec 05 parity; they remain Spec 23 / Plan 22
  after Decision 027 is Accepted.
- Still open after Package 2b: versioned template approval UI polish and full
  server PDF provenance/retention automation where not already covered by
  Decision 013.
- Future enhancement: optional Apple Wallet and Google Wallet ID-card distribution
  channel is tracked in [Plan 19](../exec-plans/active/19-mobile-wallet-id-cards.md)
  and is not required for v1 physical-card parity.
- Remaining gap: document-specific access rules for future file types beyond
  member profile photos and sevadar documents are not yet implemented.
- Remaining Spec 05 document/certificate gaps (owned by
  [Plan 09b](../exec-plans/active/09b-named-documents-and-certificate-evidence.md),
  Review — Packages 1–3 shipped; independent QA disposition remains open):
   - Centre-configurable named requirements beyond simple `is_required`
     (expiry/waiver shipped in Package 1; review state and check-in applicability
     remain open if Product expands) — ENH-005.
  - Document slot/version replacement — Package 1.
  - Stronger MIME/size/page ingest validation — Package 1.
  - Certificate scans as protected `File` uploads via `file_id` only — Package 2
    (PAR-006).
  - Protected document/certificate mutation audit + serve authz — Packages 1–2.
  - Presentation download names
    `SVD-{number}-{typecode}-v{NN}.{ext}` on single-file download — Package 3.
    Document/certificate bulk zip export deferred (Product 2026-08-07).

## Canonical Card ID and Card Lifecycle (implemented)

Owner: [Decision 040](../decisions/040-canonical-card-id-and-card-lifecycle.md),
accepted 2026-11-08 on owner approval, with the owner's later rulings recorded in its
amendment log. Delivery: [Plan 32](../exec-plans/active/32-canonical-card-id.md),
which records the evidence. Implemented on the `feat/canonical-card-id` branch: the
manual "Issue ID card" step and the separate `/id-cards/print` page are gone. Where
Decision 040 differs from older text in this spec, Decision 040 governs.

- Card ID: the backend makes it with the profile in every create path except hosted
  guests. v1 sevadars use state prefix plus v1 number. New sevadars use state prefix
  plus the six-digit reference number. The prefix comes from the database centre's
  state, with no `99` fallback. One field, `sevadar.card_id`, is unique and never
  changes. Card rows hold no copy of it, and card-number alias rows are deleted.
- QR codes: one row per code in `qr_credential`, value column `id_qr_code`, one active
  code per sevadar. v1 codes are reprinted as they are until a QR reset or "Issue new
  card".
- Card rows: one card ID with one QR code. Current statuses are Not printed, Printed
  and Given to sevadar. Closed statuses are Revoked, Card damaged and returned, Lost,
  Replaced and Cancelled. Old Damaged rows stay current. Old Returned and Revoked rows
  offer only "Issue new card".
- Printing: a reprint is PDF or Badgy on selected rows, with the same row, card ID and
  current code. Downloading does not count. "Mark printed" records format, first print
  or reprint, same or new code, and a required reason for a reprint. Only Active
  sevadars can be printed. The ID Cards screen has a multi-choice card-status filter
  with no default and selection across pages. `/id-cards/print` is removed.
- ID Cards screen: with no status filter it shows one row per Active sevadar, with
  the live card or, if none, the newest card. Choosing statuses shows every matching
  record. The selection bar has two groups: Print ("Print as PDF", "Print for
  Badgy") and Change status ("Mark printed", "Given to sevadar", "Revoke card"),
  then "Clear selection". A row opens the profile ID section. There is no separate
  card page and no ID card CSV export.
- Profile ID section: the single place for a card. It shows the card front and back as
  the PDF prints them, a coloured status tag, a greyed card when not in use, the QR
  code covered until "Show QR code", Last used, Collected by, comments and the
  single-card steps. "Add comment" works for one card here and for many cards on the
  ID Cards screen. One comment column holds them, including SIMS v1 comments.
- Activity log and exports: the activity log shows plain labels, local times and a
  reference (card ID or sevadar name). Every CSV export uses plain words, not codes.
- The first print of a card made by a QR reset or "Issue new card" counts as a
  reprint, but SIMS records the reset or new-card reason itself and does not ask.
- QR reset needs a reason (Card damaged and returned, Card lost, or Other with text).
  It is not offered while the card is Revoked or Returned. "Undo QR reset" is always
  allowed and asks for confirmation when the new card was already printed or given
  out. The Cancelled row an undo leaves is never shown as the current card.
- Revoke needs a reason and works only on a current card. The profile then offers
  "Reinstate card" (only while no newer row exists) and "Issue new card"; both need
  an Active sevadar.
- Buttons and messages: an action the user may do is always shown; when it is
  blocked, it is greyed and a click shows the server's reason. Every refusal says what
  failed, why (naming the sevadar and card ID) and how to fix it, with no internal
  words. The browser never receives a raw QR code.
- Dates: every screen and export shows dates in the database centre's time zone in
  written-month form ("02 Aug 2026, 02:14 pm"). Exports have readable `# Generated`
  and `# Filters` lines and plain status words.
- Scan messages carry no personal data. Revoked: "Card revoked. Please see the admin
  office for details." Replaced: "This card has been replaced and is no longer active.
  Please return it to the admin office."
- History: the ID and QR section lists every print, reprint, reset, undo, revoke,
  reinstate and new card with reason, actor and date and time in the database centre's
  time zone, plus a plain summary. Imported v1 prints read "Printed (format not
  known)".
- Existing data: group A (no card, no v1 card ID) stays empty and is fixed outside the
  repository. The v1 value wins over a differing card row. `99` prefixes and duplicates
  are left empty and logged. Every sevadar with a card ID and no card row gets a Not
  printed row.

Permissions:

| Code | Covers | Upgrade grant |
|---|---|---|
| `id_cards.print.pdf` (new) | Print ID cards as PDF | roles with `id_cards.write` |
| `id_cards.print.badgy` (new) | Print ID cards for Badgy | roles with `id_cards.write` |
| `id_cards.placeholder_photo.approve` | Print with a placeholder photo | unchanged |
| `qr_credential.reset` (new) | Reset a QR code; undo a reset | roles with `qr_credential.write` |
| `id_cards.revoke` | Revoke, reinstate, issue new card | unchanged |
| `id_cards.write` | Mark printed; record handover | unchanged |

Creating a sevadar needs `sevadar.write`. `qr_credential.write` is deleted.

## Scope

- Document type catalogue with allowed MIME types, size, page and expiry rules.
  Catalogue model (Product 2026-08-07 / Plan 09b): **admin-configured per
  centre**, with **optional stable `code`** for APIs and cross-centre reporting —
  not a hard-coded national enum. Platform/recommended codes may be seeded as
  data and extended later; centre-local types may omit codes. Multi-centre
  rollups use shared/reportable codes only.
- Centre-level certificate/document requirement configuration: required/optional,
  expiry, review, waiver and event/check-in applicability rules without code change.
- Member, family and sevadar document relationships.
- Certificate scans and metadata.
- ID-card register: number, issue date, expiry, status, distribution and handover.
- Batch-first card issue/print/distribution lifecycle; per-profile edits are
  exception handling, not the normal workflow.
- Existing QR/card compatibility and reissue/void history.
- Stable card/QR URL route with HTTP-to-HTTPS migration compatibility.
- Local disk and hosted object-storage adapters.
- Print-ready single and batch card/profile artefacts.
- Server-generated storage key: `{entity_uuid}/{document_type}/{blob_locator}.{ext}`;
  full `file_uuid` remains the database identity.
- Optional compact storage locator keeps the full file UUID in metadata while
  avoiding long object names; original filenames never determine addressing.
- Presentation filenames
  `SVD-{number}-{typecode}-v{NN}.{ext}` (e.g. `SVD-0123-wwcc-v02.pdf`; no
  centre namespace) applied on authenticated single-file download for documents
  and certificate evidence. Filtered bulk zip of docs/certs is deferred;
  photo/QR packaging remains Decision 021 / Badgy (Plan 08 Package 2b-badgy /
  Product 2026-08-07).
- MIME sniffing, bounded size validation, checksum and optional type-specific
  compression on ingest.
- Versioned card templates with preview, field visibility, paper/layout settings,
  centre-specific branding/return address/card-ID placement, policy classification
  and immutable rendered output metadata.
- Immutable batch-output revisions and explicit physical print-attempt results;
  rendering/downloading must not mark a card printed.
- Two printer-output adapters over the same batch snapshot (operator labels):
  - **Badgy Print (XLSX)** / BADGY PVC workflow: validated XLSX (and Decision 021
    ZIP) with centre/template-specific columns and image/data representation
    defined from the approved sample (`Text1`…`Text5`, `Image1`, `Barcode1`).
  - **Paper Print (PDF)** / A4 fold-and-sleeve workflow: versioned PDF contract
    producing multi-card A4 output with validated fields, photo, QR and return
    address from the legacy `idcard-generation` layout.
- Optional future mobile-wallet channel: Apple Wallet and Google Wallet passes with
  separate revocable QR credentials, approved field allowlist, consent, provider
  credential custody and printed-card fallback. This supplements printed cards;
  possession of a wallet pass is not identity or authorisation.

## Invariants

- Database metadata and blob lifecycle cannot diverge silently.
- Server assigns storage key; original filename is metadata only.
- A document slot has one active version unless its type explicitly permits
  multiple active files; replacement creates a version, not an unexplained
  duplicate.
- File access requires authenticated centre policy or short-lived signed URL.
- MIME is detected from bounded byte inspection, not trusted from extension or
  client header alone.
- Maximum bytes, image dimensions, PDF pages and archive depth are bounded.
- Compression is explicit per document type and never changes an archival source
  without recording the derived-file relationship.
- Replacing an uploaded file creates a version/history record and schedules the old
  object for cleanup after commit, grace/retention and legal-hold checks.
- Generated outputs use an explicit `RECORD` or `TRANSIENT` policy. Record-bearing
  outputs are immutable and superseded by linked revisions; transient outputs have
  bounded expiry. With an approved retention schedule, missing centre policy
  defaults profile sheets/ID-card outputs to `RECORD` and ad-hoc reports/exports to
  `TRANSIENT`; without that schedule, profile/card outputs are first classified as
  bounded `TRANSIENT` until approved, and other generated types remain bounded
  `TRANSIENT` until classified. Persisted outputs require an explicit timezone-aware
  UTC `retention_ttl` and `retention_expires_at` for persisted output, or approved
  `stream_ttl` and `stream_expires_at` for streamed output; failed output has neither.
  Without the applicable approved TTL, generation is rejected rather than persisted
  or streamed.
- Cleanup is bounded, idempotent and hold-aware across local `uploads`/`media` and
  hosted object storage. It removes lifecycle-eligible expired bytes even when
  superseded metadata remains for audit, without deleting required source history or
  provenance evidence.
- ID-card numbers and QR tokens are unique, revocable and auditable.
- Retired cards cannot check in.
- Storage backend is replaceable without changing API or domain services.
- Requirement rules are centre-scoped, versioned and parameterised. A centre's local
  checklist never becomes global behaviour by default.
- Orphan reconciliation is safe to dry-run, bounded and auditable.
- Printer exports use an allowlisted field contract; templates cannot issue
  arbitrary database queries or bypass field-level visibility.
- Every batch has a reproducible input snapshot, template version, row count,
  warnings, output checksum, actor record, timezone-aware UTC `generated_at` and
  effective centre/timezone context.
- Batch output revisions and print attempts are immutable, idempotent and linked
  to item-level outcomes; partial failures never hide successful or retryable rows.
- Card status transitions are explicit and append-only; booleans cannot represent
  print failure, damage, replacement, revocation or external handover safely.
- Card validity is derived from lifecycle state; post-print replacement revokes or
  voids the old card/QR before activating a replacement.
- Transport migration must not invalidate a printed card URL or require reprinting.
- Mobile wallet passes, if implemented later, use separate revocable credentials
  from printed cards so a lost phone can be revoked without forcing physical-card
  reissue.

## UX

- Upload progress, validation errors and retry state.
- Required/missing/expired document checklist.
- Preview/download controls shaped by role.
- Reissue flow explains why old card/token is revoked.
- Batch print preview includes selected records, template and output count.
- Card operations are managed from a batch workspace with item-level warnings,
  retries and reconciliation.
- Output generation, physical print confirmation and distribution are separate
  visible stages; failed items can be selected again without reversing flags.
- Distribution supports a printable/offline manifest for distributors without
  SIMS access.
- Headshot placement uses approved fixed-ratio image variants, never operator-
  selected arbitrary dimensions.
- Supports non-Latin names and centre-specific templates.
- Centre-specific requirement checklists show rule source, effective date, missing/
  expired/waived state and next action.
- Preview identifies missing fields, invalid dates, missing headshots and rows
  excluded by policy before export.

## Acceptance

- [ ] v1 document, certificate and card outcomes have signed-off parity tests.
- [ ] Centre-level requirement configuration supports required/optional documents,
  expiry windows, review states, waivers and check-in applicability without hard-
  coded centre logic.
- [ ] Upload rejects invalid type, size, page count and content.
- [ ] Storage key uses entity UUID, document type and server-generated file UUID;
  manual filenames cannot affect addressing.
- [ ] Compact locator, if used, has at least 128 bits of entropy and is never a
  truncated UUID or human identifier.
- [ ] Same-name replacement updates the document slot/version state rather than
  creating an unexplained active duplicate.
- [ ] Centre admins can select an approved document/output policy without weakening
  national, legal, audit or access minimums; rejected changes to class, TTL or
  supersession controls are tested; unauthorised, cross-centre or out-of-bounds
  changes create no policy effect and are audited; absent configuration uses the
  documented default.
- [ ] Local disk passes the initial-release storage contract; Azure Blob and S3
  remain explicit hosted adapter milestones if required.
- [ ] Known UUID alone cannot retrieve a protected file.
- [ ] Replacement leaves no untracked orphan after cleanup.
- [ ] QR reset is reversible in history before old token retirement.
- [ ] Existing printed cards remain resolvable or are explicitly retired with a migration plan.
- [ ] Existing HTTP card URLs redirect to the canonical HTTPS route without
  changing token/path or exposing additional profile data.
- [ ] Card print extract supports legacy printer/mail-merge workflows.
- [ ] Card templates have version, owner, approval and field-visibility/render
  metadata. Rendered output metadata has persistence mode, retention class, policy
  version, immutable centre/timezone/locale context ID/version/hash, SHA-256 byte
  checksum, expiry/hold reference and cleanup state; output can be reproduced or
  retrieved while retained as an archive.
- [ ] BADGY XLSX export matches an approved sample template, including column
  names, ordering, formats, image handling, SOS/centre-specific fields,
  rear-card ID placement and empty-value behaviour.
- [ ] A4 mail-merge output produces an approved PDF with matching page/card
  geometry and merge fields.
- [ ] Known legacy mail-merge PDF UX defects are covered by regression tests and
  corrected before acceptance.
- [ ] Print batches support dry-run validation, partial-failure reporting,
  repeatable regeneration and audit evidence.
- [ ] Rendering or downloading output does not mark cards printed or remove rows
  from later retry selection.
- [ ] Physical print results support idempotent success, partial, failed and
  not-printed outcomes at item level.
- [ ] Replaying print-result or distribution-manifest requests cannot duplicate
  attempts, handovers or active credentials.
- [ ] Replaying a render request with the same operation key and input hash returns
  the existing persisted output while valid, or an explicit expired/re-stream
  result according to policy; a payload conflict is rejected.
- [ ] Superseded generated outputs are never overwritten, and expired artefacts are
  removed only after retention/legal-hold checks with an auditable cleanup result.
- [ ] A distributor without SIMS access can complete a bounded handover manifest;
  later import records external attestation and exceptions without shared login.
- [ ] Card lifecycle supports print failure, damage, replacement, revocation,
  expiry, return and void states.
- [ ] One batch can manage at least fifteen cards without per-profile editing.
- [ ] Every read/download/issue/revoke action has appropriate access evidence.

## Plan

Owning plans: [08](../exec-plans/active/08-media-documents-reporting-runtime.md)
(headshots, ID-card batches/print, report provenance);
[09b](../exec-plans/active/09b-named-documents-and-certificate-evidence.md)
(named documents, certificate evidence — Review);
[22](../exec-plans/active/22-card-eligibility-and-paper-printing.md) (PVC/paper
profiles after Decision 027); [19](../exec-plans/active/19-mobile-wallet-id-cards.md)
(optional wallet);
[32](../exec-plans/active/32-canonical-card-id.md) (canonical card ID and card
lifecycle, Decision 040).

1. Add typed document metadata, storage interfaces and backend capability tests
   (foundation shipped; Plan 09b extends versions/requirements).
2. Add byte-level validation, transactional finalisation, checksums and
   policy-bounded cleanup (Plan 09b Package 1).
3. Add type-specific compression/derivative policy and malware/content scanning
   decision points (Plan 09b / later Plan 08 hosted milestones).
4. Add certificate/document requirements and expiry query service (Plan 09b).
5. Define common card data contract and template field allowlist (Plan 08 / 021).
6. Add card template versioning, approvals, render service and batch export
   (Plan 08 Package 2).
7. Add immutable output revisions, `RECORD`/`TRANSIENT` policy, supersession,
   retention cleanup and explicit print-result/retry workflow (Plan 08 Package 3 /
   Decision 013).
8. Add BADGY XLSX adapter after sample-template mapping review
   (Plan 08 Package 2b-badgy).
9. Review the supplied legacy mail-merge PDF flow, capture its data contract and
   UX defects, then implement the corrected A4 PDF adapter
   (Plan 08 Package 2b-paper — Paper Print shipped; residual UX polish as needed).
10. Add card/token lifecycle and legacy-token resolution (Plan 08 Package 2a /
    Plan 15).
11. Test access, retention/cleanup, recovery, audit, storage parity and centre
    boundaries (all owning plans).
