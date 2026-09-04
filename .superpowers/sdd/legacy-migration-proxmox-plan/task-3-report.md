# Task 3 implementation report

## Implementation

- Added immutable SQLite source access with `mode=ro&immutable=1`, `PRAGMA query_only`, sidecar rejection, integrity and foreign-key checks, exact 34-table/column validation, stable schema signatures, source size limits and stat-stable SHA-256 hashing.
- Added sorted table/column/index manifests and primary-key ordered type-aware row digests. Row reads use bounded `fetchmany` batches.
- Added symlink-safe media manifests with relative-path validation, bounded file hashing and canonical Task 2 media digests.
- Added restrictive mode-0700 run directories and mode-0600 run files with symlink and pre-existing-target rejection.
- Extended source tests for DML rejection and unchanged source digest, bounded row batches, contract validation, sidecars, media safety and workspace safety.

## Commit

Implementation commits: `9b140e9edd5b496188e27d4343540f316f50852f` (`feat(migration): add immutable source manifests`) and `f838825` (`fix(migration): retain only row digests`).

## Verification

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py` — **11 passed**, exit 0.
- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **21 passed**, exit 0.
- `git diff --check` — no output, exit 0.
- No formatter, linter or project-wide test suite was run.

## Review fixes

- Pinned the checked SQLite descriptor for immutable opening and hashing, with post-read digest/stat rechecks.
- Removed retained row payloads from source-manifest construction.
- Added component no-follow and final descriptor opens for media files.
- Added descriptor-relative, exclusive workspace directory and file creation.
- Instrumented the batch test to assert every `fetchmany` request stays within the configured bound.

Review-fix commit: `0348b81` (`fix(migration): harden manifest source workspace`).

Verification after review fixes:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **21 passed**, exit 0.
- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py` — **11 passed**, exit 0 (final run).

## Review round 2 fixes

- Kept one pinned no-follow source descriptor through the initial digest, SQLite reads and post-read digest/stat checks in both manifest and validation flows.
- Media stability now compares device, inode, type, size, mtime and ctime, excluding normal access-time updates.
- Added a regression test for access-time-only changes.

Review-round-2 commit: `8426e19` (`fix(migration): pin source and ignore media atime`).

Verification:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **22 passed**, exit 0.

## Review round 3 fixes

- Reopened each media path through the component no-follow handles after hashing and compared it with the pinned descriptor, so pathname replacement is detected.
- Added `st_ctime_ns` to source stat snapshots and all source rechecks.

Review-round-3 commit: `5701530` (`fix(migration): recheck source and media identity`).

Verification:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **22 passed**, exit 0.

## Review round 4 fixes

- Media traversal now pins every directory with a no-follow descriptor, compares the opened directory identity with the observed entry and rejects directory swaps.
- Files are hashed and reopened relative to the pinned parent descriptor, so a replacement cannot redirect the manifest outside the supplied root.

Review-round-4 commit: `cef23a2` (`fix(migration): pin media directory traversal`).

Verification:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **22 passed**, exit 0.

## Review round 5 fixes

- `open_source` now rechecks the pinned descriptor, pathname identity and sidecars before releasing it.
- Media traversal records directory metadata before scanning, rechecks after traversal and reopens each directory through its pinned parent.
- Shared entry and depth budgets are enforced while scanning, before sorting or recursion; empty directories count towards the entry budget.
- Added focused entry/depth limit coverage.

Review-round-5 commit: `43e6334` (`fix(migration): bound and recheck source traversal`).

Verification:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **23 passed**, exit 0.

## Review round 6 fixes

- Kept `max_entries` independent from the file-count limit; a nested tree with one file remains valid under `max_files=1`.
- Retained bounded file identity evidence and reopened every manifested path after traversal before accepting the manifest.
- Reopened and compared workspace roots and targets through returned paths before closing creation descriptors.
- Added nested-tree file-limit coverage.

Review-round-6 commit: `6842ad7` (`fix(migration): revalidate manifested paths`).

Verification:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **23 passed**, exit 0.

## Review round 7 fixes

- Retained bounded evidence for every scanned directory and reopened each directory through its parent in the final pass.
- Kept the total-entry limit independent from the file limit.
- Rejected workspace file modes without owner-read permission before creating a target.
- Added regression coverage for owner-write-only mode rejection.

Review-round-7 commit: `c81d770` (`fix(migration): revalidate media directories`).

Verification:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **23 passed**, exit 0.

## Review round 8 fixes

- Foreign-key validation now fetches only the first violation instead of materialising the full result set.
- Added focused instrumentation proving the fetch bound.

Review-round-8 commit: `f991311` (`fix(migration): bound foreign key validation`).

Verification:

- `cd apps/backend && uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py` — **24 passed**, exit 0.
