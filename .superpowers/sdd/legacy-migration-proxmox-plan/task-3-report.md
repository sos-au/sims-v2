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
