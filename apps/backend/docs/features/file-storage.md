# File storage & profile photos

Backend-agnostic blob storage for SIMS, plus Sevadar profile photos and household
phone-tree forms. Designed to fix the legacy "orphaned files + manual renaming"
problems and to run unchanged on a laptop (local disk) or in the cloud (Azure
Blob, later S3).

## Shape

```
{entity_id}/{document_type}/{file_id}.{ext}     # server-generated storage key
```

- A human never names a file → no manual-renaming drift.
- The DB `file` row is the **source of truth**; the blob is derived. That's what
  prevents orphans (a GC sweep reconciles blobs against rows).
- `{entity_id}/` prefix makes "everything for this member" a one-prefix op
  (cleanup, reconciliation).

## Components

| Piece | Where |
|---|---|
| Storage interface (`save/open/delete/exists/list/url`) | `app/storage/base.py` |
| Local-disk backend (laptop) | `app/storage/local.py` |
| Azure Blob backend (lazy SDK import) | `app/storage/azure.py` |
| Backend factory (`get_storage()`, by `STORAGE_BACKEND`) | `app/storage/__init__.py` |
| `file` table (authoritative row) | `app/models/file.py` + migrations `0017`, `0038` |
| `sevadar.photo_file_id` FK (written only by Sevadar photo flow) | `app/models/sevadar.py` |
| Ingest / serve / replace / GC | `app/services/files.py` |
| Serve route `GET /api/v1/files/{id}` | `app/api/routes/files.py` |
| Sevadar photo upload/delete | `POST/DELETE /api/v1/sevadars/{id}/photo` |
| Family phone-tree upload/delete | `POST/DELETE /api/v1/families/{id}/phone-tree` |
| `photo_url` in responses | sangat lists + sevadars list/detail for Sevadar records |
| Frontend: `fileUrl()`, upload hooks, Avatar `src` | `src/lib/api.ts`, `people-api.ts`, profile/list pages |
| Bulk import | `scripts/import_sevadar_photos.py` |
| Legacy headshot backfill | `scripts/backfill_headshots.py` + `app/services/headshot_backfill.py` |

## Settings (`app/core/config.py`)

```
STORAGE_BACKEND=local|azure|s3      # default local
STORAGE_LOCAL_ROOT=./uploads        # local backend
MAX_UPLOAD_MB=25                    # hard cap
AZURE_STORAGE_CONNECTION_STRING=... # azure backend
AZURE_STORAGE_CONTAINER=sims-files
```

## Ingest pipeline (images)

Validate-by-decoding (never trust the client `Content-Type`), then **re-encode**:
EXIF-stripped (incl. GPS), auto-oriented, cropped by submitted rectangle or
centre-cropped by fallback to the fixed 800x1000 4:5 v1 headshot master, flattened
to RGB and JPEG q85. Inputs must be at least
400x500 after EXIF orientation. This validates the file, neutralises
polyglot/malicious payloads, and compresses in one pass. Allowlist:
JPEG/PNG/WEBP/MPO. Write order is **blob → row**, with a compensating blob delete
if the row write fails.

The upload API accepts a normalised operator crop rectangle; omitted fields use
deterministic centre crop. Each new canonical master emits named `card_print`,
`profile` and `thumbnail` variants with source-file provenance and fixed sizes.
Existing stored files are not silently rewritten and may have legacy dimensions.
A bounded backfill/version gate is required before those rows qualify as
canonical card-print input.

Run `python scripts/backfill_headshots.py` for a dry-run report. Use
`--apply --limit N` for an explicit batch; each run caps `N` at 500 and leaves
replaced source rows soft-deleted for audit and later GC. If a scan reports a
`next_cursor`, pass it as `--after-id` on the next run to continue past clean
masters.

## Serving — capability URLs

`GET /files/{id}` streams through the app (works for every backend) and requires
an authenticated, centre-scoped read permission. Derivative ids resolve through
their current canonical master, so replacing or deleting a photo revokes access
to all variants. `Cache-Control: private, max-age=86400` + `ETag` (a new photo →
new id, so caching is safe).

## GC / orphans

`app/services/files.py::purge_files(older_than_days, dry_run)`:
- hard-deletes soft-deleted files (blob + row) past the grace period, and
- removes orphan blobs (keys in storage with **no** `file` row).
`known_keys` includes soft-deleted rows so their pending blobs aren't purged
early. Run periodically (script/cron — not yet scheduled).

## Bulk import (`scripts/import_sevadar_photos.py`)

Source: `{number}_{Centre}_{First}_{Last}.jpg` (Django re-upload suffixes ok).
**Matching key:** `base64decode(sevadar.qr_code).split(':')[0]` == filename
number → attach to that sevadar's member. Safety: newest-by-mtime per number,
skip tiny placeholders (`--min-bytes`), skip if a photo exists (idempotent),
**skip + flag** when filename vs DB name disagree (no token overlap and no
space-stripped containment) to avoid attaching the wrong face. `--dry-run`.

Local run (photos on host, mounted into the container):
```
docker compose run --rm -v "/Users/abhi/media/sevadars:/import:ro" app \
  python scripts/import_sevadar_photos.py /import --dry-run     # then without --dry-run
```
First local run: **1902 imported**, 8 name-mismatches flagged for manual review,
135 numbers with no sevadar.

## Deploy to prod (not done yet — needs Azure Blob)

1. Provision storage (RG `sots` is empty today):
   ```
   az storage account create -n sotssimsphotos -g sots -l australiaeast --sku Standard_LRS --kind StorageV2
   az storage container create --account-name sotssimsphotos -n sims-files --public-access none
   ```
2. App settings on `sots-sims-mel-api`: `STORAGE_BACKEND=azure`,
   `AZURE_STORAGE_CONNECTION_STRING=...`, `AZURE_STORAGE_CONTAINER=sims-files`.
3. Build/deploy the backend image (Pillow + azure-storage-blob are in `pyproject`/lock).
4. Run Alembic `upgrade head` on prod MySQL (includes derivative migration `0038`).
5. Run the import against prod (Azure backend) with the photos mounted.

## Known follow-ups

- Waitlist / rotation / sidebar avatars don't yet carry `photo_url` (would need
  those responses extended).
- S3 backend stub only (`get_storage()` raises NotImplementedError).
- GC is a function/script; no scheduled job yet.
- 8 import name-mismatches need manual photo assignment via the UI.
