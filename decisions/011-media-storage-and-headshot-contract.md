# Decision 011: Media Storage and Headshot Contract

Status: Review
Date: 2026-07-26
Owner: Lead developer
Approvers: Product, Privacy, Security, QA
Related: Decision 020

## Decision Requested

Make uploaded files addressable, validated, portable across laptop storage and hosted object storage. Make headshots consistent across web views and ID-card templates.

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

## Current Evidence

SIMS v2 already has generic `File` row, UUID-based key shape, image normalisation, local disk and Azure adapters. General-document validation still needs byte-level MIME detection. S3 not implemented. Image normalisation keeps source aspect ratio instead of enforcing headshot contract.

## Open Decisions

- Approve final headshot ratio, pixel bounds, derivative variants after card template review. Proposal: 4:5 portrait.
- Decide if malware scanning required before hosted production use.
- Decide retention period for replaced originals and derived variants.
- Decide if Azure, S3, or both required for first hosted release.

## Acceptance Evidence

- Same upload contract passes local, Azure, S3 adapter tests.
- Invalid MIME, extension mismatch, oversized content, malformed image/PDF, excessive dimensions/pages rejected.
- Operator crop differences produce identical geometry and derivative dimensions.
- Failed metadata writes and storage failures leave no untracked blob.
- Reconciliation finds and reports orphaned objects without deleting in dry-run.
