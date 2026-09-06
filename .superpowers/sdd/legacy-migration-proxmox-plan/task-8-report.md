# Task 8 report — operations migration

## Changed files

- `apps/backend/app/legacy_migration/stages/operations.py`
- `apps/backend/app/legacy_migration/stages/__init__.py`
- `apps/backend/app/legacy_migration/runner.py`
- `apps/backend/app/legacy_migration/mappings.py`
- `apps/backend/app/legacy_migration/mappings/decisions.schema.json`
- `apps/backend/tests/test_legacy_migration_operations.py`
- `apps/backend/tests/test_legacy_migration_sevadars.py`

## Implemented

- Added deterministic event-type, event, area and waitlist projections with source-ID joins.
- Added parent-first hierarchy ordering with duplicate, missing-parent and cycle blockers.
- Added complete source row ledgers for event, area, assignment and waitlist rows. Assignment scope conflicts carry exact dependent source IDs and row hashes and require reviewed area decisions or explicit archive rationale.
- Added date, status, role and transport mapping through the reviewed field/code bundle.
- Integrated the operations stage after sevadars and added pre-validation scope issue discovery.
- Extended reviewed decision schema with `selected_area_id` for reviewed target-area decisions.

## Verification

Command:

```text
set -a; source .env.test; set +a; uv run pytest -q tests/test_legacy_migration_operations.py
```

Result: 5 tests passed.

Command:

```text
set -a; source .env.test; set +a; uv run pytest -q tests/test_legacy_migration_operations.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_ledger.py tests/test_legacy_migration_source.py tests/test_legacy_migration_sevadars.py
```

Result: 39 tests passed.

Command:

```text
uv run python -m py_compile app/legacy_migration/stages/operations.py app/legacy_migration/stages/__init__.py app/legacy_migration/runner.py app/legacy_migration/mappings.py
```

Result: passed with no output.

Command:

```text
git diff --check -- apps/backend/app/legacy_migration/stages/operations.py apps/backend/app/legacy_migration/stages/__init__.py apps/backend/app/legacy_migration/runner.py apps/backend/app/legacy_migration/mappings.py apps/backend/app/legacy_migration/mappings/decisions.schema.json apps/backend/tests/test_legacy_migration_operations.py apps/backend/tests/test_legacy_migration_sevadars.py
```

Result: passed with no output.

## Limitations

- The source contract has no separate waitlist-contact-history table or caller identity. The stage preserves caller fields in the source row ledger and maps available waitlist state/date fields; no fabricated contact-attempt rows are created.
- The deployed legacy area schema stores category and area code references rather than explicit parent IDs. The stage imports detail rows and exposes generic hierarchy validation for explicit parent-ID inputs; source code parent projections require reviewed source code rows and centre scope.
- No formatter, linter or project-wide suite was run, as required. Full CI remains the lead agent's responsibility.
