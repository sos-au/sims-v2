# Task 9 report

## Scope

Standalone legacy certificate/document evidence migration and media copying. No Compose, deployment, proxy, DNS, TLS, startup or `simsctl` changes.

## Verification

Commands run from `apps/backend`:

- `uv run python -m compileall -q app/legacy_migration app/services/files.py`
  - Result: passed with no output.
- `APP_ENV=test SECRET_KEY=test-only PUBLIC_APP_ORIGIN=http://localhost:3000 uv run pytest tests/test_legacy_migration_media.py tests/test_legacy_migration_sevadars.py -q`
  - Result: 26 passed.
- `git diff --check`
  - Result: passed with no output.
- Disposable migration smoke using generated SQLite/media fixture
  - Result: migration reached the expected blocked status; media and disposition ledgers sealed without inventory errors.

The media ledger uses source primary-key columns, reserves the `__unsafe__/` namespace, and marks person/family phonetrees archive-only unless a family target exists. Publication uses bounded no-follow copies and seals the complete media root. Family and sevadar media links point to published candidate media. Catalogue names are preserved; archive-only fields are not projected.

No production database or media was used.
