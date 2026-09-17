# Migration media derivatives Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Optimise migrated sevadar profile photos into the existing headshot variants and serve the correct derivative to each API and check-in surface.

**Architecture:** Extend the existing headshot service with one deterministic JPEG normaliser and use it from the migration media helpers. Migration profile-photo rows point to a normalised content-addressed master and deterministic derivative rows; source references retain the raw source digest while the media ledger records every stored output blob. Add a variant query to the authenticated file route and make each API surface request either `thumbnail` or `profile`; the check-in component presents that portrait derivative in a responsive 4:5 frame.

**Tech Stack:** Python 3.14, FastAPI, SQLModel, Pillow, pytest, React, TypeScript, Vitest, CSS.

**Spec:** `docs/superpowers/specs/2026-09-13-migration-media-derivatives.md`

## Global Constraints

- Use the existing headshot dimensions exactly: master/card_print 800x1000, profile 400x500, thumbnail 160x200.
- Use JPEG quality 85 with `optimize=True`, EXIF transpose, RGB conversion and a centred 4:5 fit for the master.
- Keep source manifest and `media-references.json` raw source checksum/size; record transformed stored checksum/size in File rows and the target media ledger.
- Keep content-addressed media keys under `blobs/{sha256[:2]}/{sha256}` and deterministic migration IDs.
- Preserve review and approved-omission behaviour for missing, unsafe, invalid, undecodable, animated or oversized profile media.
- Keep file authorisation and cache policy unchanged; allow only `master`, `card_print`, `profile`, and `thumbnail` variants.
- Keep frontend authenticated direct API delivery with Next Image `unoptimized`; do not add remote image optimisation configuration.
- Do not edit unrelated working-tree files, local migration input data, or stale Impeccable context files.
- Write tests first, run each new test red, then implement the smallest passing change.

---

### Task 1: Share deterministic headshot processing

**Files:**
- Modify: `apps/backend/app/services/headshots.py`
- Modify: `apps/backend/app/services/files.py`
- Test: `apps/backend/app/tests/test_headshot_contract.py`

**Interfaces:**
- Produces `HEADSHOT_MASTER_SIZE: tuple[int, int]`, `HEADSHOT_MAX_PIXELS: int`, `normalise_headshot_bytes(raw: bytes, *, size: tuple[int, int] = HEADSHOT_MASTER_SIZE) -> bytes`, and `headshot_variant_bytes(master_data: bytes, variant: str) -> bytes` from `app.services.headshots`.
- `normalise_headshot_bytes` raises `ValueError` for empty, undecodable, animated, or over-limit images and returns deterministic JPEG bytes for a decodable single-frame image.
- `headshot_variant_bytes` accepts exactly the keys in `HEADSHOT_VARIANTS`, returns the master bytes unchanged for `card_print`, and renders the named JPEG derivative for `profile` or `thumbnail`.

- [ ] **Step 1: Write the failing tests**

Add tests to `test_headshot_contract.py` that create Pillow JPEG bytes and assert:

```python
def test_normalise_headshot_bytes_applies_canonical_master_contract() -> None:
    raw = _jpeg_bytes((1600, 800), orientation=6)
    data = normalise_headshot_bytes(raw)
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "JPEG"
        assert image.size == (800, 1000)
        assert image.mode == "RGB"


def test_headshot_variant_bytes_renders_existing_variant_sizes() -> None:
    master = normalise_headshot_bytes(_jpeg_bytes((800, 1000)))
    assert headshot_variant_bytes(master, "card_print") == master
    with Image.open(io.BytesIO(headshot_variant_bytes(master, "profile"))) as profile:
        assert profile.size == (400, 500)
    with Image.open(io.BytesIO(headshot_variant_bytes(master, "thumbnail"))) as thumbnail:
        assert thumbnail.size == (160, 200)
```

Also assert that an animated GIF and an image whose declared dimensions exceed `HEADSHOT_MAX_PIXELS` raise `ValueError`.

- [ ] **Step 2: Run the focused tests and verify the expected red failure**

Run from `apps/backend`:

```bash
uv run pytest app/tests/test_headshot_contract.py -q
```

Expected: collection or assertion failure because the new exported helpers do not exist.

- [ ] **Step 3: Implement the shared processing helpers**

Move the canonical dimensions and pixel limit into `headshots.py`, set Pillow’s `Image.MAX_IMAGE_PIXELS` there, implement `normalise_headshot_bytes` with `ImageOps.exif_transpose`, RGB conversion, single-frame and declared-dimension checks, `ImageOps.fit(..., Image.Resampling.LANCZOS, centering=(0.5, 0.5))`, and JPEG quality 85/optimisation. Implement `headshot_variant_bytes` from `HEADSHOT_VARIANTS`.

Update `_variant_bytes` callers to use the new helper. Update `_validate_and_normalize_image` in `files.py` to call `normalise_headshot_bytes` for the second-pass encode while preserving its existing HTTP validation, crop validation, minimum source dimensions, and response tuple.

- [ ] **Step 4: Run the focused tests and verify green**

```bash
uv run pytest app/tests/test_headshot_contract.py -q
```

Expected: all headshot contract tests pass, including the existing crop, orientation, minimum-size and invalid-image tests.

- [ ] **Step 5: Commit the shared processing change**

```bash
git add apps/backend/app/services/headshots.py apps/backend/app/services/files.py apps/backend/app/tests/test_headshot_contract.py
git commit -m "feat: share canonical headshot processing"
```

---

### Task 2: Normalise migrated profile photos and create variants

**Files:**
- Modify: `apps/backend/app/legacy_migration/media.py`
- Modify: `apps/backend/app/legacy_migration/stages/sevadars.py`
- Modify: `apps/backend/app/legacy_migration/runner.py`
- Modify: `apps/backend/tests/test_legacy_migration_media.py`
- Modify: `apps/backend/tests/test_legacy_migration_sevadars.py`

**Interfaces:**
- Produces `normalise_media_file(source_root: Path, relative_path: str | os.PathLike[str], *, max_bytes: int = DEFAULT_MAX_MEDIA_BYTES) -> NormalisedMedia` and `write_media_bytes(data: bytes, destination_root: Path, destination_relative_path: str | os.PathLike[str], *, expected_sha256: str | None = None, expected_size: int | None = None, max_bytes: int = DEFAULT_MAX_MEDIA_BYTES) -> MediaCopyResult` from `app.legacy_migration.media`.
- `NormalisedMedia` contains `data: bytes`, `sha256: str`, and `size: int`.
- `_photo_reference` stores the normalised master and all `HEADSHOT_VARIANTS` rows, with `source_file_id` set on derivatives and IDs from `context.target_id("file", f"{source_ref.source_primary_key}:{variant}")`.
- `_build_media_ledger` uses normalised master/profile/thumbnail/card_print output digests for valid profile photos and includes each unique derivative blob entry; invalid profile photos retain raw digest/size and review disposition.

- [ ] **Step 1: Write failing media-helper tests**

Add a valid JPEG fixture test to `test_legacy_migration_media.py` that calls `normalise_media_file` and asserts the returned bytes are JPEG 800x1000 with a digest matching `sha256(data)`. Add a `write_media_bytes` test that writes a known payload to `blobs/aa/<digest>`, verifies the bytes and safe destination, and verifies the expected digest/size checks reject a mismatch with `MediaCopyError`.

- [ ] **Step 2: Run the helper tests and verify red**

```bash
uv run pytest tests/test_legacy_migration_media.py -q -k 'normalise_media_file or write_media_bytes'
```

Expected: collection failure because the helper interfaces do not exist.

- [ ] **Step 3: Implement bounded normalisation and atomic byte writes**

In `media.py`, reuse `_root`, `_open_source`, the existing copy bounds and destination safety. Read the source through a bounded descriptor without following symlinks, call `normalise_headshot_bytes`, convert processing exceptions to `MediaCopyError`, and return the transformed digest/size. Add an atomic temporary-file writer with fsync, `os.replace`, existing-file digest reuse, expected digest/size checks, and post-write verification.

- [ ] **Step 4: Run the helper tests and verify green**

```bash
uv run pytest tests/test_legacy_migration_media.py -q -k 'normalise_media_file or write_media_bytes'
```

Expected: the new helper tests pass.

- [ ] **Step 5: Write failing migration integration tests**

Add a migration test that replaces the synthetic `photos/600.bin` reference with a real JPEG, runs `run_migration(..., publish=False)`, queries the target `file` rows for the migrated sevadar, and asserts:

```python
assert {(row.variant, row.image_width, row.image_height) for row in files} == {
    ("master", 800, 1000),
    ("card_print", 800, 1000),
    ("profile", 400, 500),
    ("thumbnail", 160, 200),
}
assert all(row.source_file_id is None for row in files if row.variant == "master")
assert all(row.source_file_id == master.id for row in files if row.variant != "master")
```

Assert the master bytes decode as 800x1000 JPEG, every stored key exists, the sevadar pointer is the master ID, and `media-references.json` contains the raw source `sha256`/`size` plus `stored_sha256`, `stored_size`, and `transformed: true`. Assert the media ledger includes each unique stored variant digest.

- [ ] **Step 6: Run the migration integration test and verify the expected red failure**

```bash
uv run pytest tests/test_legacy_migration_sevadars.py -q -k 'profile_photo_derivatives'
```

Expected: assertion failure because migrated profiles currently store the raw source file and no variants.

- [ ] **Step 7: Integrate normalised master and deterministic derivatives**

In `_photo_reference`, retain the raw `media_hash`/`size` for source evidence, normalise the source after signature validation, write the master to the transformed digest blob path, construct the master File with JPEG metadata and 800x1000 dimensions, then render/write `card_print`, `profile`, and `thumbnail` using `headshot_variant_bytes`. Store derivative rows with `variant`, `source_file_id`, dimensions, JPEG content type and transformed checksums. On processing/write failure, use the existing approved-review path and do not create target File rows.

Extend `_record_photo_reference` so successful profile records keep `sha256`/`size` as source values and add `stored_sha256`, `stored_size`, `transformed`, and a list of stored variant metadata. Keep missing/invalid records unchanged apart from absent transform fields.

In `_build_media_ledger`, use `normalise_media_file` for valid profile images when `media_root` is available. Use the transformed master digest/size in the database entry and add unique output digests for all four variants to the blob entries. Keep the raw source behaviour when `media_root` is `None` so source-only ledger unit tests remain deterministic. Preserve `PHOTO_MEDIA_REVIEW` and `MISSING_APPROVED` dispositions for processing failures.

- [ ] **Step 8: Run migration tests and verify green**

```bash
uv run pytest tests/test_legacy_migration_media.py tests/test_legacy_migration_sevadars.py -q
```

Expected: all focused migration tests pass, including existing invalid/missing/review cases and the new derivative assertions.

- [ ] **Step 9: Commit migration derivatives**

```bash
git add apps/backend/app/legacy_migration/media.py apps/backend/app/legacy_migration/stages/sevadars.py apps/backend/app/legacy_migration/runner.py apps/backend/tests/test_legacy_migration_media.py apps/backend/tests/test_legacy_migration_sevadars.py
git commit -m "feat: optimise migrated profile photos"
```

---

### Task 3: Serve requested photo variants through authorised URLs

**Files:**
- Modify: `apps/backend/app/services/files.py`
- Modify: `apps/backend/app/api/routes/files.py`
- Modify: `apps/backend/app/api/routes/qr_credentials.py`
- Modify: `apps/backend/app/api/routes/sevadars.py`
- Modify: `apps/backend/app/api/routes/sangat.py`
- Modify: `apps/backend/app/api/routes/waitlist.py`
- Modify: `apps/backend/app/services/id_card_paper_print.py`
- Modify: `apps/backend/app/services/id_cards.py`
- Modify: `apps/backend/app/services/rotation_service.py`
- Modify: `apps/backend/app/tests/test_route_authz.py`
- Modify: `apps/backend/app/tests/test_qr_credentials.py`

**Interfaces:**
- `photo_url(photo_file_id: str | None, variant: str = "master") -> str | None` emits `/api/v1/files/{id}` for master and `/api/v1/files/{id}?variant={variant}` for an allowed non-master variant.
- `serve_file` accepts `variant: Literal["master", "card_print", "profile", "thumbnail"] = Query("master")`, resolves the live derivative from a master, and authorises the resolved file through the current ownership query. If no derivative exists, it serves the master. Existing direct derivative IDs and non-photo files retain their current behaviour.
- API consumers use `thumbnail` for list/summary/card surfaces and `profile` for detail/QR preview surfaces.

- [ ] **Step 1: Write failing URL and route tests**

Add a service test asserting:

```python
assert photo_url("file-1") == "/api/v1/files/file-1"
assert photo_url("file-1", "profile") == "/api/v1/files/file-1?variant=profile"
```

Extend `test_route_authz.py` with an authorised master plus live profile derivative, patch `open_file`, request `/files/{master.id}?variant=profile`, and assert the response body comes from the derivative and its media type is JPEG. Also assert a missing requested derivative falls back to the master. Extend the QR preview test to assert its `person.photo_url` ends with `?variant=profile` when the sevadar has a master photo.

- [ ] **Step 2: Run the focused route tests and verify red**

```bash
uv run pytest app/tests/test_route_authz.py app/tests/test_qr_credentials.py -q -k 'variant or derivative or preview'
```

Expected: assertion or request failure because `photo_url` does not emit variants and the file route ignores the query.

- [ ] **Step 3: Implement variant URL resolution and map API surfaces**

Add the allowlisted query parameter and resolve only a live derivative whose `source_file_id` equals the requested master and whose variant matches. Keep the existing ownership, permission, centre-scope, audit and cache branches unchanged except that streaming metadata comes from the resolved row. Preserve direct derivative-ID authorisation.

Add the optional variant argument to `photo_url`. Update API call sites deliberately: QR preview and sevadar/sangat/waitlist detail responses use `profile`; sevadar/sangat/waitlist/id-card/rotation list or summary responses use `thumbnail`. Do not change export, guest-handoff or paper-print byte loaders, which already select derivatives directly.

- [ ] **Step 4: Run focused route tests and verify green**

```bash
uv run pytest app/tests/test_route_authz.py app/tests/test_qr_credentials.py app/tests/test_member_photo_phone_tree.py -q
```

Expected: all focused file, QR and photo response tests pass.

- [ ] **Step 5: Commit variant serving**

```bash
git add apps/backend/app/services/files.py apps/backend/app/api/routes/files.py apps/backend/app/api/routes/qr_credentials.py apps/backend/app/api/routes/sevadars.py apps/backend/app/api/routes/sangat.py apps/backend/app/api/routes/waitlist.py apps/backend/app/services/id_card_paper_print.py apps/backend/app/services/id_cards.py apps/backend/app/services/rotation_service.py apps/backend/app/tests/test_route_authz.py apps/backend/app/tests/test_qr_credentials.py
git commit -m "feat: serve profile photo variants"
```

---

### Task 4: Make check-in and checkout portrait-safe

**Files:**
- Modify: `apps/frontend/src/components/attendance/qr-check-in.tsx`
- Modify: `apps/frontend/src/app/globals.css`
- Modify: `apps/frontend/src/components/attendance/qr-check-in.test.tsx`

**Interfaces:**
- `PersonDetails` keeps the existing accessible `role="img"` and `aria-label="Sevadar photo"`, but uses class `qr-check-in-person-photo` for both image and initial fallback.
- The check-in photo frame uses a portrait 4:5 aspect ratio, `max-width: 400px`, centred layout, and a short-landscape height bound. The existing direct authenticated URL remains unchanged on the frontend; the backend response supplies `?variant=profile`.

- [ ] **Step 1: Write the failing component test**

Add a test that resolves a preview with `person.photo_url: "/api/v1/files/master"`, then asserts the photo role has class `qr-check-in-person-photo` and a `background-image` containing `/api/v1/files/master`. Add a fallback assertion that the same class is present when `photo_url` is null.

- [ ] **Step 2: Run the component test and verify the expected red failure**

From `apps/frontend`:

```bash
npx vitest run src/components/attendance/qr-check-in.test.tsx
```

Expected: failure because the current inline photo/fallback divs have no shared class.

- [ ] **Step 3: Implement the responsive portrait frame**

Replace the duplicated inline sizing styles with `qr-check-in-person-photo` on both branches, keep only branch-specific background/content styles inline, and add CSS equivalent to:

```css
.qr-check-in-person-photo {
  width: min(100%, 400px);
  aspect-ratio: 4 / 5;
  margin-inline: auto;
  border-radius: 12px;
}

@media (max-height: 640px) and (orientation: landscape) {
  .qr-check-in-person-photo {
    width: auto;
    height: min(42dvh, 300px);
  }
}
```

Keep `background-position: center` and `background-size: cover`; do not add Next remote image configuration or replace the authenticated direct URL with a public asset URL.

- [ ] **Step 4: Run component tests and verify green**

```bash
npx vitest run src/components/attendance/qr-check-in.test.tsx
```

Expected: all check-in and checkout tests pass, including the new portrait class assertions.

- [ ] **Step 5: Commit the responsive check-in change**

```bash
git add apps/frontend/src/components/attendance/qr-check-in.tsx apps/frontend/src/app/globals.css apps/frontend/src/components/attendance/qr-check-in.test.tsx
git commit -m "feat: use portrait check-in photos"
```

---

### Task 5: Verify the complete feature

**Files:**
- Verify only; no source edits unless a preceding test exposes a defect.

- [ ] **Step 1: Run backend formatting and focused regression suites**

From `apps/backend`:

```bash
uv run ruff check app tests
uv run ruff format --check app tests
uv run pytest app/tests/test_headshot_contract.py tests/test_legacy_migration_media.py tests/test_legacy_migration_sevadars.py app/tests/test_route_authz.py app/tests/test_qr_credentials.py app/tests/test_member_photo_phone_tree.py -q
```

- [ ] **Step 2: Run frontend quality gates for changed code**

From `apps/frontend`:

```bash
npx eslint src/components/attendance/qr-check-in.tsx src/components/attendance/qr-check-in.test.tsx
npx prettier --check src/components/attendance/qr-check-in.tsx src/components/attendance/qr-check-in.test.tsx src/app/globals.css
npx vitest run src/components/attendance/qr-check-in.test.tsx
```

- [ ] **Step 3: Run the Impeccable manual detector**

From the repository root:

```bash
node .claude/skills/impeccable/scripts/detect.mjs --json apps/frontend/src/components/attendance/qr-check-in.tsx apps/frontend/src/app/globals.css
```

Review the output for changed-surface findings. Do not repair stale PRODUCT.md, DESIGN.md or `.impeccable/design.json` as part of this feature.

- [ ] **Step 4: Run a real application smoke check when the local frontend/backend services are available**

Start the repository’s Compose-backed services, open the check-in route in the browser, exercise a preview with a photo, and confirm the image is portrait-oriented, remains readable in checkout mode, and does not overflow a short landscape viewport. If the required services are unavailable, report the exact unavailable prerequisite and rely on the focused behavioural tests plus detector output.

- [ ] **Step 5: Review the branch diff and status**

```bash
git diff --check HEAD~4..HEAD
git status --short --branch
```

Confirm only the planned spec, plan, backend and frontend files are changed in the isolated worktree. Do not push or merge until the repository governance CI sequence is run and origin/main is merged immediately before any push.
