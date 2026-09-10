# Task 6 report

## Delivered

- Added deterministic legacy identity migration for users, local identities and PBKDF2 credentials.
- Added strict Django PBKDF2-SHA256 parsing with canonical digest and UTF-8 salt preservation.
- Added reviewed role precedence, national superuser handling, custom centre roles, persisted UserCentreRole assignments and per-source relationship dispositions.
- Excluded Django sessions from import and retired their hashed source identifiers.
- Added current-policy password rehash on successful legacy login, equalised low-iteration verification work and restricted forced-change sessions.
- Added forced password change endpoint and standalone `/change-password` page with strict relative redirect handling.
- Added migration stage exports, runner source inventory, schema migration, protected reconciliation artefacts and refreshed API contracts.
- Added canonical email collision handling, deferred username/email reservation until validated migration, archive counting, and heterogeneous six-forced-user reconciliation coverage with inactive outcomes, exact force-change count, custom-role MIGRATE and DEACTIVATE decision outcomes.

## Verification

- `uv run pytest -q app/tests/test_local_auth.py app/tests/test_login_throttle.py` — 26 passed.
- `APP_ENV=test SECRET_KEY=12345678901234567890123456789012 uv run pytest -q tests/test_legacy_migration_identities.py -W ignore` — 9 passed.
- `APP_ENV=test SECRET_KEY=12345678901234567890123456789012 uv run pytest -q tests/test_legacy_migration_people.py -W ignore` — 5 passed.
- `uv run python -m py_compile app/legacy_migration/mappings.py app/legacy_migration/stages/identities.py app/legacy_migration/runner.py app/services/local_auth.py` — passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_mappings.py -W ignore` — 12 passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_contract.py tests/test_legacy_migration_ledger.py -W ignore` — 15 passed.
- `uv run python -m json.tool app/legacy_migration/mappings/fields.v1.json` and `uv run python -m py_compile app/legacy_migration/mappings.py app/legacy_migration/stages/identities.py` — passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_identities.py tests/test_legacy_migration_mappings.py tests/test_legacy_migration_contract.py tests/test_legacy_migration_ledger.py -W ignore` — 36 passed.
- `uv run python -m py_compile app/legacy_migration/mappings.py app/legacy_migration/stages/identities.py tests/test_legacy_migration_identities.py` — passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q app/tests/test_local_auth.py app/tests/test_auth_service.py app/tests/test_audit_service.py -W ignore` — 51 passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_identities.py -W ignore` — 9 passed with Django checker.
- `npx vitest run --config vitest.config.ts src/components/shell/auth-gate.test.ts src/lib/utils.test.ts` — 13 passed.
- `npx vitest run --config vitest.component.config.ts src/components/shell/topbar.test.tsx` — 2 passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_identities.py app/tests/test_local_auth.py app/tests/test_auth_service.py app/tests/test_audit_service.py -W ignore` — 61 passed.
- `npx vitest run --config vitest.config.ts src/components/shell/auth-gate.test.ts src/lib/utils.test.ts` — 13 passed.
- `npx vitest run --config vitest.component.config.ts src/app/auth-pages.test.tsx src/components/shell/topbar.test.tsx` — 6 passed.
- `uv run python -m py_compile app/legacy_migration/stages/identities.py app/tests/test_local_auth.py tests/test_legacy_migration_identities.py` — passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_identities.py app/tests/test_local_auth.py app/tests/test_auth_service.py app/tests/test_audit_service.py -W ignore` — 63 passed.
- `npx vitest run --config vitest.config.ts src/components/shell/auth-gate.test.ts src/lib/utils.test.ts` — 13 passed.
- `npx vitest run --config vitest.component.config.ts src/app/auth-pages.test.tsx src/components/shell/topbar.test.tsx` — 6 passed.
- `uv run python -m py_compile app/services/local_auth.py app/legacy_migration/stages/identities.py app/legacy_migration/mappings.py app/tests/test_local_auth.py tests/test_legacy_migration_identities.py` — passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_identities.py app/tests/test_local_auth.py app/tests/test_auth_service.py app/tests/test_audit_service.py -W ignore` — 63 passed.
- `npx vitest run --config vitest.config.ts src/components/shell/auth-gate.test.ts src/lib/utils.test.ts` — 13 passed.
- `npx vitest run --config vitest.component.config.ts src/app/auth-pages.test.tsx src/components/shell/topbar.test.tsx` — 6 passed.
- `uv run python -m py_compile app/services/local_auth.py app/legacy_migration/stages/identities.py app/legacy_migration/mappings.py tests/test_legacy_migration_identities.py app/tests/test_local_auth.py` — passed.
- `APP_ENV=test SECRET_KEY=test-secret uv run pytest -q tests/test_legacy_migration_identities.py -W ignore` — 14 passed, including custom-role MIGRATE/DEACTIVATE, reviewed-role reservation, and archived-collision decision coverage.
- `uv run python -m py_compile app/legacy_migration/stages/identities.py tests/test_legacy_migration_identities.py` — passed.
- Synthetic migration smoke — reference succeeded; identity and people stages blocked only on reviewed source issues; no runner failure.

## Known limitations

- Full project validation and frontend checks remain with the lead. Frontend project-wide checks were not run under the Task 6 brief.
- Focused migration tests use `-W ignore` for an unrelated SQLAlchemy SQLite finalisation warning.
