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

## Review round 2 verification

- Resolved families are inserted and flushed before membership rows. SQLite foreign keys are enabled for target connections and checked before ledger sealing.
- Centre IDs are compared in canonical string form while target IDs use original source values. Decisions are validated against the immutable source identity, known family issues and centre inventory, then retained in `resolved-decisions.json`.
- Archive decisions bind the complete current family membership ID/hash set. Membership rows retain their reviewed audit-field mappings. Family audit fields are not overwritten by address projection fields.
- Destination parents inside the source media root are rejected before source hashing or target creation. Person address mapping is validated before one final person disposition is recorded.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_people.py -q` — `5 passed`.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_contract.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_source.py tests/test_legacy_migration_ledger.py -q` — `41 passed`.
- Narrow Alembic upgrade/downgrade/upgrade smoke — passed.
- Validated archive-decision smoke — `ARCHIVED_EXCEPTION` family ledger outcome and retained decision file observed; fixture remained `BLOCKED` only for its independent unknown-gender issue.
- Archive evidence smoke with two current memberships — family and both membership rows received `ARCHIVED_EXCEPTION`.
- Corrected disposable fixture smoke — `SEALED`, one family and two membership rows inserted, `PRAGMA foreign_key_check` returned no rows.

## Review round 3 verification

- Family-centre `MIGRATE` decisions accept a reviewed selected centre without an unrelated role assignment, while source and membership evidence remain exact.
- Person addresses retain mapped audit actors; family location projection copies only reviewed location fields and preserves family audit actors.
- Migration writes to a run-owned target path. A blocked or failed run returns that private target; only a sealed target is published to the requested destination.
- Target initialisation failures produce a `FAILED` stage and run-owned `final-report.json`.
- Focused and prior migration tests passed normally: `46 passed`.
- Alembic upgrade/downgrade/upgrade smoke passed.
- The reviewed decision schema no longer forces centre selections to carry role assignments; issue-aware validation enforces the role requirement only for access decisions and permits family-centre decisions.
- Person phone-tree references are retained with stable source row IDs and row hashes in `media-references.json`.
- Family dependent evidence uses one canonical `(family_id, id)` order in pre-validation and staging.
- The runner rechecks the source manifest after target initialisation and before migration stages.
- Sealed runs retain an immutable read-only candidate in the run root and publish a separate read-only database copy.
- Invalid suburb mappings now remain quarantined without a duplicate transformed ledger entry.
- `APP_ENV=test SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_people.py tests/test_legacy_migration_contract.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_source.py tests/test_legacy_migration_ledger.py -q` — `46 passed`.
- Migration module compilation and the narrow Alembic upgrade/downgrade/upgrade smoke passed.

## Review round 5 verification

- The post-initialisation source check now rebuilds both database and media manifests and requires both digests to match the original manifest.
- People and family centre resolution uses only centres successfully imported by the reference stage.

## Review round 6 verification

- Centre target IDs are cached only after successful reference-row mapping; dependent people and families therefore quarantine when a centre import is rejected.
- Boolean contact preferences map `0`/`False` to `NO`, `1`/`True` to `YES`, and null to `UNSPECIFIED`.
- Sealed evidence is written before the destination copy is published.
- Source table scans use bounded `fetchmany` batches; addresses and family relationships use indexed per-row or per-family queries.
- Resolved family-centre issues remain in issue artefacts without blocking the stage.
- Validated archive decisions record family and member archive outcomes before any live family or address mapping.
- Focused migration tests: `46 passed`; migration module compilation passed; narrow Alembic upgrade/downgrade/upgrade smoke passed.

## Review round 7 verification

- Publication copies to a private sibling, fsyncs the completed file, atomically links without overwrite, removes the sibling, and fsyncs the destination parent.
- Address state transforms use `AustralianState`; invalid states are quarantined in both suburb and person/family projections.
- Family membership processing enforces the configured per-family bound and streams quarantine ledger entries when the bound is exceeded.
- Family-centre decisions now allow only implemented `MIGRATE` and `ARCHIVE` resolutions.
- Focused migration tests: `46 passed`; migration module compilation passed; narrow Alembic upgrade/downgrade/upgrade smoke passed.

## Review round 8 verification

- Centre target IDs enter the context cache only after `Centre` construction and flush succeed.
- `FAMILY_MEMBER_LIMIT` issues reject migration decisions instead of silently applying quarantine.
- Publication mode `0400` is applied with `fchmod` before file fsync and atomic exposure.
- Focused migration tests: `46 passed`; migration module compilation passed; narrow Alembic upgrade/downgrade/upgrade smoke passed.

## Review round 9 verification

- A final media manifest is rebuilt after all migration stages and compared before provenance and candidate sealing.
- Resolved decisions, media references, candidate manifest and final report use atomic JSON writes with file and run-directory fsyncs; the retained target is chmodded and fsynced before candidate creation.
- Reconciliation digest rows are streamed with bounded `fetchmany` batches instead of retaining the complete projection payload.
- Focused migration tests: `46 passed`; migration module compilation passed; narrow Alembic upgrade/downgrade/upgrade smoke passed.
- A disposable run that mutates source media after the people stage is rejected as `FAILED` with `source media changed during migration`.

## Review rounds 10–13 verification

- Source inventory binding now spools expected source keys to a temporary SQLite store instead of retaining all source references in memory.
- Fresh-target validation rejects symlink components at every path level. WAL checkpoints require a non-busy result and leave no SQLite sidecars before hashing or sealing.
- Ledger files are durable before the final report is written. Sealed evidence files are chmodded `0400`, fsynced, and the retained target parent directory is fsynced before publication.
- `APP_ENV=development SECRET_KEY=test-only uv run pytest tests/test_legacy_migration_source.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_contract.py tests/test_legacy_migration_ledger.py tests/test_legacy_migration_people.py` — `46 passed`.
- Target symlink, WAL checkpoint, and evidence sealing smoke checks passed. Alembic upgrade-to-head smoke passed.

## Review round 14 verification

- Final evidence sealing now removes write permission from the run root and all non-target evidence directories.
- Failed expected-inventory seals remain recoverable and keep inventory enforcement active for later completion.
- Destination validation rejects `..` components and uses the same absolute checked path for directory creation and publication.
- Focused migration tests: `46 passed`; migration module compilation passed.
- Symlink, dot-dot, directory-seal, ledger-recovery, and Alembic upgrade-to-head smoke checks passed.

## Review round 15 verification

- Media-root containment now checks the canonical destination parent before fresh-target validation can create any parent directories.
- Post-seal fsync and publication failures now write an external failure receipt and return `FAILED` without modifying sealed evidence.
- Focused migration tests: `46 passed`; migration runner compilation passed.
- Canonical media containment and post-seal publication-failure receipt smoke checks passed.
- Alembic upgrade-to-head smoke passed.

## Review round 16 verification

- Source and media manifests are retained as protected `source-manifest.json` and `media-manifest.jsonl` evidence before migration stages.
- Mapping bundle files and directory metadata are fsynced before blocked runs can return.
- Receipt-write failures preserve the original publication error and omit a receipt path when no receipt was written.
- Focused migration tests: `46 passed`; migration module compilation passed.
- Manifest, mapping durability, receipt failure, and Alembic upgrade-to-head smoke checks passed.

## Review round 17 verification

- Address rows without both suburb and state now receive a `QUARANTINED` disposition instead of a false transformed target.
- Source-evidence and target-parent setup failures return `FAILED` with a retained final report and the original error.
- Run-root creation fsyncs the new run directory and every newly created parent directory entry.
- Focused migration tests: `46 passed`; migration modules compilation passed.
- Empty-address quarantine, guarded setup failure, directory durability, and Alembic upgrade-to-head smoke checks passed.

## Review round 18 verification

- Blank suburb/state values now quarantine dependent people and family address projections instead of publishing incomplete live addresses.
- Row disposition storage uses temporary SQLite uniqueness checks and streams sorted JSONL output without retaining the migration ledger in memory.
- Publication fsyncs the exposed destination link before cleanup and durably removes it when publication durability fails.
- Focused migration tests: `46 passed`; migration modules compilation passed.
- Empty-address dependency, streamed ledger, guarded publication, and Alembic upgrade-to-head smoke checks passed.
