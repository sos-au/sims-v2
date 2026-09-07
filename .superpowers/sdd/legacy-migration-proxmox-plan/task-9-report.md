# Task 9 report

## Scope

Standalone legacy certificate/document evidence migration and media copying. No Compose, deployment, proxy, DNS, TLS, startup or `simsctl` changes.

## Verification

Commands run from `apps/backend`:

- `APP_ENV=test SECRET_KEY=test-only uv run pytest -q tests/test_legacy_migration_media.py tests/test_legacy_migration_sevadars.py::test_sevadars_import_card_qr_alias_language_and_contact_projections`
  - Result: 5 passed.
- `APP_ENV=test SECRET_KEY=test-only uv run python -m compileall -q app/legacy_migration app/services/files.py`
  - Result: passed with no output.
- `git diff --check`
  - Result: passed with no output.
- Disposable migration smoke using generated SQLite/media fixture
  - Result: all stages reached expected blocked/reconciliation outcomes; no inventory/publication exception.

The media ledger uses source primary-key columns, including `family_id`, and the candidate media tree uses durable digest/publication handling. Family and sevadar media links point to published candidate media. Catalogue names are preserved; archive-only fields are not projected.

No production database or media was used.
