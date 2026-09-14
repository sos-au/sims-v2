# Migration media derivatives design

**Date:** 2026-09-13
**Status:** Approved in conversation

## Goal

Make migrated sevadar profile photos safe and cheap to render on mobile without weakening migration provenance or file access controls.

## Behaviour

- A successfully migrated `sevamgmt_sevadar.image` becomes a canonical JPEG master at exactly 800x1000 pixels.
- Master processing applies EXIF orientation, converts to RGB, centre-crops with a 4:5 fit, and saves JPEG quality 85 with optimisation enabled. The migration accepts decodable legacy image formats, rejects animated or oversized/decompression-bomb images, and reports processing failures as `PHOTO_MEDIA_REVIEW`.
- The migration creates the existing `card_print` (800x1000), `profile` (400x500), and `thumbnail` (160x200) variants. Every variant points to the master with `source_file_id`; IDs remain deterministic for repeatable migration runs.
- Stored media remains content-addressed under `blobs/{sha256[:2]}/{sha256}`. The source media manifest and `media-references.json` retain the original source checksum and size. File rows and the target media ledger record the transformed stored checksum and size. The target ledger includes each unique master/derivative blob.
- Missing, unsafe, signature-invalid, undecodable, animated, or oversized profile photos retain the current review/approved-omission behaviour. No target file row is created for an omitted photo.
- `photo_url(file_id, variant="master")` emits an optional `variant` query for profile-photo consumers. The file route accepts only `master`, `card_print`, `profile`, or `thumbnail`, resolves a live derivative from a master, and falls back to the master when a requested derivative is absent. Authorisation remains based on the current sevadar ownership and centre scope.
- List and summary API responses use `thumbnail`; detail and QR check-in/checkout responses use `profile`. Existing document, family, export and print behaviour remains unchanged.
- The frontend continues to use direct authenticated API URLs with Next Image `unoptimized`. The check-in/checkout photo uses a portrait-safe 4:5 frame, a maximum width of 400px, and a compact height-bounded layout in short landscape viewports. The fallback initial uses the same frame.

## Non-goals

- No change to cache policy or file access permissions.
- No repair of stale Impeccable product/design context files.
- No changes to unrelated working-tree files or local migration input data.
