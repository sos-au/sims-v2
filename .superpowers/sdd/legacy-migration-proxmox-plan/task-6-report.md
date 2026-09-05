# Task 6 report

## Delivered

- Added deterministic legacy identity migration for users, local identities and PBKDF2 credentials.
- Added strict Django PBKDF2-SHA256 parsing with canonical digest and UTF-8 salt preservation.
- Added role precedence through the reviewed mapping bundle, national superuser handling, custom centre roles, relationship ledger entries and redacted reconciliation counts.
- Excluded Django sessions from import and archived their source rows.
- Added current-policy password rehash on successful legacy login, with bounded work for low-iteration failures.
- Added restricted sessions and stable `PASSWORD_CHANGE_REQUIRED` protection for forced password changes.
- Added forced password change endpoint and standalone `/change-password` page.
- Added migration stage exports, runner source inventory, schema migration and refreshed API contract artefacts.
- Applied review fixes for decision pre-validation, inactive/deactivated identity dispatch, relationship dispositions, hashed session-retirement references, identity reconciliation projection, assignment IDs and redirect preservation.
- Applied round-two fixes for persisted role assignments, archive dispatch, identity-invalid decisions, equalised low-iteration verification, hashed session source references and direct-permission relationship evidence.

## Verification

- `uv run pytest -q app/tests/test_local_auth.py app/tests/test_login_throttle.py` — 26 passed.
- `APP_ENV=test SECRET_KEY=12345678901234567890123456789012 uv run pytest -q tests/test_legacy_migration_identities.py -W ignore` — 9 passed.
- `APP_ENV=test SECRET_KEY=12345678901234567890123456789012 uv run pytest -q tests/test_legacy_migration_people.py -W ignore` — 5 passed.
- Combined round-two rerun — 26 auth/throttle, 9 identity and 5 migration tests passed.
- Migration smoke with the synthetic immutable source — reference succeeded; identity and people stages blocked only on reviewed source issues; no runner failure.
- `uv run python -m py_compile app/services/local_auth.py app/api/routes/auth.py app/api/deps.py app/legacy_migration/stages/identities.py app/legacy_migration/runner.py` — passed.
- `uv run python ../../scripts/verify_api_contract.py --write` — PASS.
- `npx openapi-typescript ../../packages/api-contracts/openapi.json -o ../../packages/api-contracts/openapi-types.ts` — generated successfully.

## Known limitations

- Full project validation remains with the lead. Frontend project-wide checks were not run under the Task 6 brief.
- The synthetic identity test needs `-W ignore` because SQLAlchemy emits an unrelated unclosed SQLite connection warning while finalising the test process.
