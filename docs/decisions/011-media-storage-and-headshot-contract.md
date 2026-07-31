# Decision 011: Media Storage and Headshot Contract

Status: Accepted
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Privacy, Security, QA
Related: Decision 020
Approval evidence: User approved Decision 011 on 2026-07-31. V1 headshot
dimensions are pinned by Decision 010 and this contract.

## Decision Requested

Make uploaded files addressable, validated, portable across laptop storage and hosted object storage. Make headshots consistent across web views and ID-card templates.

## Initial Release Boundary

- Initial release supports local disk on laptops and locally operated servers.
  Azure Blob and S3 are hosted-deployment milestones, not initial-release
  blockers.
- Initial local deployments require bounded MIME, size, dimension, page and image
  normalisation checks. Malware scanning is deferred until hosted or externally
  exposed upload is approved.

## Proposed Direction

- Full UUID storage keys OK, stay default. Where strict filename limit exists, use separate 128-bit URL-safe `blob_locator` — no UUID truncation.
- Recommended key: `{entity_uuid}/{document_type}/{blob_locator}.{canonical_ext}`.
- `File` metadata authoritative. Original filename = display metadata only.
- Server detects MIME from bounded content inspection, validates declared size, decoded dimensions/pages, stored size, then computes SHA-256.
- Image ingest applies EXIF orientation, strips metadata, enforces approved crop/aspect contract, writes canonical master plus deterministic variants.
- Compression type-specific and recorded. Never replace archival source with unrecorded derived file.
- Storage interface covers save, open, delete, exists, list, signed access. Local disk, Azure Blob, S3 implementations share this contract.
- Ingest uses compensating cleanup, soft-delete grace periods, bounded orphan reconciliation with dry-run evidence.
- No facial recognition, face matching, biometric embeddings.

## Review Note: Original Filenames and Portable Local Media

User review on 2026-07-30 questioned whether original filenames are worth
retaining and asked for a v1-like database plus media-folder backup experience.
This note is retained implementation guidance.

- Original filename is not needed for storage integrity, addressing or security.
  It must never become a path, object key, URL authority, audit payload or log
  field.
- Retain original filename only as optional, bounded display metadata for
  document types where operators benefit from seeing the uploader's label. For
  profile photos and generated artefacts, prefer no retained original filename
  or a generated display label.
- When retained, store only a basename-like, length-bounded display value after
  normalisation. The server-generated `storage_key` remains authoritative.
- Initial local deployments should expose one stable data directory outside the
  replaceable app package, with database and `media/` roots easy to locate.
  Operators should use an app-generated verified backup bundle, not raw live-file
  copying.

## Current Evidence

SIMS v2 already has generic `File` row, UUID-based key shape, image normalisation, local disk and Azure adapters. General-document validation still needs byte-level MIME detection. S3 not implemented. New image uploads enforce the pinned 800x1000 headshot contract and emit named card/profile/thumbnail derivatives with immutable source provenance; existing files need a bounded backfill before canonical card use.

## Card Template Review

- Supplied BADGY artwork shows a landscape card with a portrait photo window of
  approximately 4:5. V1 canonical headshot master is fixed at 800x1000 pixels;
  card print is 800x1000, profile is 400x500 and thumbnail is 160x200. Templates
  control placement and presentation, not these source dimensions.
- Front template uses `SOS`; centre name is variable rather than a global
  `Melbourne` value. Rear template uses a centre-specific return address.
- Card ID remains the human-readable value at the top right of the rear card.
  These template fields are data/configuration, not hard-coded media content.

## Open Decisions

- Keep the pinned headshot dimensions versioned with the template contract. Any
  future size change requires a new template/derivative version and migration
  evidence; clients must not choose dimensions.
- Retention for replaced originals and derived variants is parameterised by
  media/document type. National Admin defines approved defaults and bounds;
  Centre Admin selects an approved option for its centre.
  Changes are versioned and audited and cannot weaken legal-hold, active-master,
  access or centrally approved minimum controls. Exact policy values and cleanup
  automation are post-initial-release work.
- Reconsider malware scanning when hosted or externally exposed uploads enter
  scope; it is not an initial local-deployment blocker.
- Select Azure Blob, S3 or both when a hosted release is approved. Local disk is
  the initial-release backend.
- Exact Windows/macOS data-directory paths, `media/` migration from any current
  `uploads/` roots and verified local backup UX remain Plan 14/09 implementation
  decisions.

## Acceptance Evidence

- Local-disk upload contract passes initial-release tests. Azure and S3 adapter
  parity is required only for their approved hosted milestones.
- Invalid MIME, extension mismatch, oversized content, malformed image/PDF, excessive dimensions/pages rejected.
- Operator crop differences produce identical geometry and derivative dimensions.
- Retention-policy choices are centre-scoped, bounded, versioned and audited;
  implementation evidence is required after the initial release.
- Failed metadata writes and storage failures leave no untracked blob.
- Reconciliation finds and reports orphaned objects without deleting in dry-run.
