# Task 1 report: UAT domain contract

## Implementation

- Replaced `SevdarStatus` with `SevadarStatus` across backend code and tests. The enum now has exactly `Active`, `Cancelled`, `On Break`, `Pipeline`, `Closed`, and `Blocked`.
- Updated `GenderEnum`, `TitleEnum`, and `SangatStatus` to the approved values.
- Replaced `SevaRole` with the approved 12-role set. `SevaStatus` is unchanged.
- Removed Sangat-owned `email`, `birth_year`, and `current_occupation` fields from models and request/read schemas. Added authoritative `email` to Sevadar and kept birth year and occupation on Sevadar.
- Removed live Sevadar `verified` and `last_verified_at` fields from the model, schemas, routes, exports, fixtures, and generated OpenAPI types. Certificate manual verification remains available.
- Updated API routes, duplicate detection, reports, waitlist filters, exports, legacy migration mappings, and all backend enum callsites for the new ownership and values.
- Updated operational and synthetic fixture payloads. Removed obsolete legacy configuration code rows.
- Added Alembic migration `0115_domain_contracts.py` with fresh-schema enum/column changes and SQLite trigger-safe table rebuilds. No data conversion is performed.
- Regenerated `packages/api-contracts/openapi.json` and `openapi-types.ts`.

## TDD evidence

Initial contract tests were run before production changes and failed in three expected places:

- Missing `SevadarStatus` symbol.
- Sangat create schema still exposed `email`, `birth_year`, and `current_occupation`.
- Sangat model still exposed those fields.

After implementation, all contract tests passed.

## Verification

From `apps/backend`:

- `uv run pytest app/tests/test_schema_integrity.py app/tests/test_fixtures.py app/tests/test_sevadar_registration.py -q`
  - Result: `34 passed`.
- `uv run python ../../scripts/verify_api_contract.py`
  - Result: `PASS: API contract artefacts are current`.
- `git diff --check`
  - Result: passed with no output.

The brief's `scripts/verify_api_contract.py` path does not exist under `apps/backend`; the repository script is at `../../scripts/verify_api_contract.py` and was run with the backend environment.

## Self-review

- Confirmed no `SevdarStatus` references remain in source or generated contracts.
- Confirmed no live `Sevadar.verified` or `Sangat.email`/`birth_year`/`current_occupation` references remain in backend source. Certificate manual verification references are intentional.
- Full project test and lint suites were not run because the task brief specified focused validation commands.

## Commit

- SHA: `cd84f68`
- Subject: `feat(domain): update UAT contract`

## Review fix report

- Persisted `SevadarStatus` enum values as the approved title-case strings through an explicit SQLAlchemy enum column and updated raw SQL status predicates.
- Removed stale Sangat email and birth-year reads from exports and hosted-guest handoff. Sevadar now supplies those values.
- Restored the export `centre_id` and `search` query parameters, rejected unknown fields on the changed request bodies, and preserved the `SangatCreate2` one-of schema.
- Updated the legacy migration and demo fixtures for Sevadar-owned fields, removed the obsolete email backfill script, and kept migration behaviour free of production data conversion.
- Updated affected tests and regenerated both API contract artefacts.
- Updated ID-card status checks and gender placeholder selection for the approved enum values.

## Review fix verification

- `uv run --directory apps/backend pytest app/tests/test_schema_integrity.py app/tests/test_fixtures.py app/tests/test_sevadar_registration.py app/tests/test_attendance_reconciliation.py app/tests/test_sevadar_list_export.py app/tests/test_sangat_list_export.py app/tests/test_family_list_export.py app/tests/test_sangat_identity_matching.py app/tests/test_qr_credentials.py app/tests/test_hosted_guest_and_temporary_subjects.py -q`
  - Result: `80 passed`.
- `uv run --directory apps/backend pytest app/tests/test_identifiers.py -q`
  - Result: `14 passed`.
- `uv run --directory apps/backend pytest app/tests/test_id_card_paper_print.py app/tests/test_seva_report.py -q`
  - Result: `22 passed`.
- `uv run --directory apps/backend python ../../scripts/verify_api_contract.py --write`
  - Result: `PASS: API contract artefacts are current`.
- `npm run contract:generate` from `apps/frontend`
  - Result: `openapi.json → openapi-types.ts`.
- `uv run --directory apps/backend python -m py_compile` over all amended backend modules
  - Result: passed with no output.
- Formatters, linters, and project-wide suites were not run, as required for the focused review-fix pass.

## Scoped re-review round 2 fix report

- Removed retired Sangat email, birth-year and current-occupation fields from the Add/Edit form state, controls and request payloads. Removed the stale create payload field from `test_profile_scope`.
- Removed retired Sevadar verification from the Add/Edit form state and controls, and removed the stale list/profile verification client surface. Certificate manual verification remains unchanged.
- Replaced Sevadar status filters, badges, defaults and options with `Active`, `Cancelled`, `On Break`, `Pipeline`, `Closed` and `Blocked`.

### Verification

Command:

```text
npx vitest run --config vitest.component.config.ts 'src/app/(app)/sangat/new/page.test.tsx' 'src/app/(app)/sangat/[sangatId]/edit/page.test.tsx'
```

Exact output:

```text
 RUN  v4.1.10 /Users/uk/Projects/rssb-aureconSystem/sims_v2/sims-v2-worktrees/sims-v2-uat-domain-work/apps/frontend


 Test Files  2 passed (2)
      Tests  3 passed (3)
   Start at  09:34:40
   Duration  966ms (transform 108ms, setup 249ms, import 488ms, tests 249ms, environment 754ms)
```

Command:

```text
uv run --directory apps/backend pytest app/tests/test_schema_integrity.py app/tests/test_fixtures.py app/tests/test_sevadar_registration.py app/tests/test_profile_scope.py -q
```

Exact output:

```text
....................................                                     [100%]
```

Formatters, linters and project-wide test suites were not run.

