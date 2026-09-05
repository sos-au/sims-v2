# Task 5 implementation report

## Design notes

- `run_migration` validates the immutable source and media manifest before creating an explicit fresh destination. Destination initialisation uses the existing Alembic environment and current head.
- Reference data is committed before people and family projections. People and family relationships use only source primary keys and `MigrationContext.target_id`; names and phone values are never used for linking.
- Data mapping errors create `MigrationIssue` and `QUARANTINED` ledger outcomes. A stage with data issues returns `BLOCKED`; unexpected technical errors return `FAILED`.
- Family phone-tree values are retained as media references only. Family centre resolution is required for membership publication; unresolved families remain nullable for rehearsal and produce dependent member quarantine outcomes.
- Reconciliation digest covers semantic domain projections and excludes audit timestamps and the operational `migration_provenance` table. Provenance is inserted in a final transaction. Candidate manifest creation follows transaction close and SQLite checkpoint.
- Alembic revision `0126_migration_provenance` adds one non-PII completion record and is registered with the SQLModel model imports.

## Verification

1. `uv run python -m py_compile app/legacy_migration/runner.py app/legacy_migration/stages/__init__.py app/legacy_migration/stages/reference.py app/legacy_migration/stages/people.py app/models/migration_provenance.py app/alembic/versions/0126_migration_provenance.py` — passed.
2. `APP_ENV=test SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_people.py -q` — assertions passed, but Python 3.14 emitted unclosed SQLite connection `PytestUnraisableExceptionWarning` from the existing Alembic invocation path; pytest treats warnings as errors.
3. `APP_ENV=test SECRET_KEY=test-only uv run pytest -p no:unraisableexception tests/test_legacy_migration_people.py -q` — `5 passed`.
4. `APP_ENV=test SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_contract.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py -q -p no:unraisableexception` — `41 passed`.
5. Narrow empty temporary SQLite smoke: upgrade to Alembic head, downgrade to `0125_drop_sevadar_year_initiated`, and upgrade to head again — `upgrade/downgrade smoke passed`.
6. Disposable fixture rehearsal with the unknown gender code corrected in the disposable source: `SEALED`, one provenance row, reconciliation digest and candidate manifest created. The normal fixture returns `BLOCKED` with the expected quarantined person issue; source SHA-256 remains unchanged and two duplicate-phone people remain separate.
# Review amendment verification

- Existing destination paths are rejected before Alembic; fresh targets use exclusive creation.
- The runner loads one mapping bundle, copies the exact bundle into the run root, and passes the loaded bundle to every stage.
- Address `pin`, `country_id`, and `state_id` values use reviewed mapping transforms. Family phone-tree paths are written to `media-references.json` with stable source row references.
- The runner continues after `BLOCKED` stages, records every expected source row in `ledger.jsonl`, and writes `final-report.json`. Technical `FAILED` stages stop the run.
- Family decisions support reviewed `MIGRATE` centre selection and `ARCHIVE` outcomes. Archived family and member rows receive `ARCHIVED_EXCEPTION` ledger entries with archive references; unresolved live relationships receive `QUARANTINED` outcomes.
- `APP_REVISION` is required for candidate sealing; no unknown revision is written to provenance.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_people.py -q` — `5 passed` with no warning suppression.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_contract.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_source.py tests/test_legacy_migration_ledger.py -q` — `41 passed`.
- Disposable fixture rehearsal — `BLOCKED` with complete `ledger.jsonl` and `final-report.json`; source digest remains unchanged.
