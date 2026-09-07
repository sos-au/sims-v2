# Task 9 report

## Scope

Standalone legacy certificate/document evidence migration and media copying. No Compose, deployment, proxy, DNS, TLS, startup or `simsctl` changes.

## Verification

Commands run from `apps/backend`:

- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_media.py tests/test_legacy_migration_sevadars.py::test_sevadars_import_card_qr_alias_language_and_contact_projections`
  - Result: 5 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run python -m compileall -q app/legacy_migration app/services/files.py`
  - Result: passed with no output.
- Disposable migration smoke using generated SQLite/media fixture
  - Result: all migration stages reached expected blocked/reconciliation outcomes; no runner inventory or publication exception.
- `git diff --check`
  - Result: passed with no output.

The media ledger covers database references, unique blobs and unreferenced files. Candidate media is hashed and published beside the candidate database. Missing evidence can use the reviewed `ARCHIVE` decision path and retains metadata with a null file link.

No production database or media was used.
