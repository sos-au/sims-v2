# Task 9 verification report

Date: 2026-09-02
Branch: `feat/sims-v2-uat-domain-work`

## Environment

- Backend `uv sync --locked`: `Resolved 73 packages in 3ms`; `Checked 64 packages in 9ms`.
- Frontend initially reported `node --version`: `v26.8.1`; `npm --version`: `11.19.0`.
- `nvm use 24.18.0`: `command not found: nvm`.
- Installed npm 12.0.1. Final local frontend runtime: Node `v26.8.1`, npm `12.0.1`. `npm ci --ignore-scripts` completed with the exact warning: `npm warn EBADENGINE ... required node 24.18.0 ... current node v26.8.1`; `added 711 packages in 9s`.
- Docker Compose: `Docker Compose version v5.4.0`.
- Playwright: `Version 1.62.0`.

## Repository gates

Commands:

```text
uv run --project apps/backend --locked python scripts/verify_api_contract.py
PASS: API contract artefacts are current

uv run python scripts/validate_docs.py docs
PASS: documentation validated at docs

uv run python scripts/validate_schema_refs.py
PASS: runtime SQL table references match SQLModel declarations
```

The brief's literal `uv run python scripts/verify_api_contract.py` was also run. It failed before the project dependency was selected:

```text
ModuleNotFoundError: No module named 'fastapi'
```

The CI-compatible project-qualified command above passed.

## Backend gates

```text
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test python -m app.cli verify-test-database
PASS: disposable SQLite database path verified: .../apps/backend/.local/test-sims.db

uv run --locked --env-file .env.test alembic heads
0119_person_delete_triggers (head)

uv run --locked mypy app
... notes for untyped test functions ...
Success: no issues found in 386 source files
```

Initial full Ruff results were not clean: `17 diagnostics in 13 files`; `ruff format --check .` reported `48 files would be reformatted, 364 files already formatted`. Scoped repairs were formatted and checked:

```text
uv run --locked ruff check app/api/routes/sangat.py app/services/person_deletion.py app/services/pipeline.py
All checks passed!

uv run --locked ruff format --check app/api/routes/sangat.py app/services/person_deletion.py app/services/pipeline.py
3 files already formatted
```

A full backend run was required and was run twice:

```text
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests -q
[100%]
... exit code 1 ...
```

The final full run retained failures caused by stale domain fixtures and expectations: direct `SevaArea` fixtures without required `parent_centre_id`; legacy `Sevadar` status values during migration; legacy title expectation `Mr` instead of approved `MR`; stale `Centre.centre_type` usage; stale Sangat birth-year SQL projection; old duplicate-review message expectation; and a skill-retirement source scan that includes the approved migration. The deletion failures present in the first run were repaired; `pytest app/tests/test_person_deletion.py -q` then produced `11 passed`.

A fresh disposable migration was also run:

```text
rm -f /tmp/sims-task9-migration.db && DB_URL=sqlite:////tmp/sims-task9-migration.db APP_ENV=test uv run --locked --env-file .env.test alembic upgrade head && DB_URL=sqlite:////tmp/sims-task9-migration.db APP_ENV=test uv run --locked --env-file .env.test alembic current
... all migrations through 0119_person_delete_triggers ...
0119_person_delete_triggers (head)
```

No development `db.sqlite3` was used.

## Frontend gates

```text
npm run contract:check
[exit 0; no error output]

npm test
Test Files  8 passed (8)
Tests  39 passed (39)
Test Files  15 passed (15)
Tests  68 passed (68)
```

The brief's exact `npm test -- --run` was run. Unit tests reached `39 passed`, then npm 12 rejected the forwarded nested flag:

```text
npm error code EUNKNOWNCONFIG
npm error Unknown cli flag:
  - --run
```

The component test command was also run directly and passed:

```text
npm run test:component -- --run
Test Files  15 passed (15)
Tests  68 passed (68)
```

Final lint and typecheck are blocked only by existing rotation files outside the approved Task 9 repair scope:

```text
npm run lint
19 problems (19 errors, 0 warnings)
... src/components/rotation/board.tsx: 'Icon' is not defined (12)
... src/components/rotation/feedback-dialog.tsx: 'Icon' is not defined (7)

npm run typecheck
19 diagnostics in 2 files
... same two rotation files, TS2304 'Icon'
```

Final formatting remains blocked by 18 pre-existing branch files, including rotation and unrelated UAT files:

```text
npm run format
Code style issues found in 18 files. Run Prettier with --write to fix.
```

Final build compiled successfully, then stopped at the same rotation TypeScript defect:

```text
npm run build
Compiled successfully
Failed to type check.
./src/components/rotation/board.tsx:428:22
Type error: Cannot find name 'Icon'.
Next.js build worker exited with code: 1 and signal: null
```

## Browser smoke

`npm run test:e2e:harness` was run with Docker Compose and Playwright. Images built and the backend container became healthy. The frontend container failed its production TypeScript check at the same rotation `Icon` defect. The harness then reported:

```text
Error: Timed out waiting for http://localhost:13100/sign-in: fetch failed
```

Compose log evidence is in `apps/frontend/.cache/playwright/compose.log`: backend healthy; frontend build reached `Failed to type check` at `src/components/rotation/board.tsx:428:22`. No browser flow could start after this runtime blocker.

## Repairs committed

Commit: `46b55f6 fix(task9): repair scoped verification failures`

Repairs were limited to approved duplicate review, permanent deletion, Pipeline typing/trigger behaviour and catalogue stale test/type contracts. The deletion trigger repair was verified by `11 passed` deletion tests. No diagnostics were suppressed.

## Final scope review

- Guardrail/instruction file diff against `origin/main`: empty.
- Retained deletion event code records only deletion type, grouped counts, actor, centre, reason and operation metadata; no personal old/new values are retained.
- Migration graph has one head: `0119_person_delete_triggers`.
- Initial review against `origin/main` found allocation changes in:
  `apps/frontend/src/app/(app)/allocation/page.tsx` and
  `apps/frontend/src/app/(app)/reports/allocation/page.tsx`. The final
  scope-correction pass restored both files exactly; see the evidence below.
- `git diff --check`: no whitespace errors.


## Final verification repairs

- Restored the existing Icon imports in apps/frontend/src/components/rotation/board.tsx and feedback-dialog.tsx; rotation behaviour was not changed.
- Updated resolve_sevadar_selection to recognise the approved visible Active status while retaining the existing selection semantics. This fixed the stale bulk-card fixture path, which now reaches the intended missing_photo preflight result.
- Restored fractional SQLite updated_at trigger behaviour for check_in_rule in migration 0119_person_delete_triggers.py. The full migration path had replaced this trigger with whole-second precision, which made the existing timestamp invariant fail.
- Updated the Sangat edit component test for the approved ownership contract: Sangat edits submit only the waitlist checkbox and do not resubmit Sevadar-owned Pipeline fields. Added npm argument forwarding so the brief's exact npm test -- --run command runs both suites under npm 12.

## Final gate evidence


do not interpret this as source code; exact evidence follows:

uv run --locked ruff check .
All checks passed!

uv run --locked ruff format --check .
412 files already formatted

uv run --locked mypy app
Success: no issues found in 386 source files

PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests -q
final run: all tests passed (100%); command exited 0

uv run --project apps/backend --locked python scripts/verify_api_contract.py
PASS: API contract artefacts are current

uv run python scripts/validate_docs.py docs
PASS: documentation validated at docs

uv run python scripts/validate_schema_refs.py
PASS: runtime SQL table references match SQLModel declarations

PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test python -m app.cli verify-test-database
PASS: disposable SQLite database path verified: .../.local/test-sims.db

uv run --locked --env-file .env.test alembic heads
0119_person_delete_triggers (head)

Disposable upgrade/current check: 0119_person_delete_triggers (head)

npm run contract:check
exit 0

npm run lint
exit 0

npm run typecheck
exit 0

npm test -- --run
Test Files 8 passed (8); Tests 39 passed (39)
Test Files 15 passed (15); Tests 68 passed (68)

npm run format
All matched files use Prettier code style!

npm run build
Compiled successfully; TypeScript and static page generation completed.

Focused repair proof:
uv run --locked --env-file .env.test pytest app/tests/test_bulk_operations.py::test_card_preflight_reports_missing_photo_without_writing app/tests/test_check_in_policy_migration.py::test_migration_enforces_unique_tour_rule_and_refreshes_updated_at -q
2 passed

npm run test:component -- --run
Test Files 15 passed (15); Tests 68 passed (68)

Browser smoke:
npm run test:e2e:harness:install
Chromium v1234, FFmpeg v1011 and Chromium headless shell v1234 downloaded.
npm run test:e2e:harness
24 passed (1.4m)

The first browser harness attempt failed because the local Playwright Chromium executable was absent. The supported install command resolved this environment setup blocker before the passing rerun.

The exact root command uv run python scripts/verify_api_contract.py remains unavailable without selecting the backend project dependency: it raises ModuleNotFoundError: No module named fastapi. The project-qualified command above passes and is the CI-compatible evidence.

## Repair self-review

- git diff --check was clean after the repairs.
- No guardrail or instruction files were changed.
- Retained deletion events contain only non-personal deletion metadata; no personal duplicate/deletion values are retained.
- The migration graph has one head, and disposable migration checks used /tmp/task9-migration.db, not db.sqlite3.
- This report's initial scope warning was resolved by the correction recorded
  below: allocation pages now match `origin/main`; placement retains only the
  required model-compatibility edits.

## Scope correction after final review

The reported allocation scope violation is removed. Both allocation page files
now match `origin/main` exactly:

```text
git diff origin/main -- 'apps/frontend/src/app/(app)/allocation/page.tsx' 'apps/frontend/src/app/(app)/reports/allocation/page.tsx'
<no output>
```

The shared `useSevaAreaFullTree` hook retains the approved centre-scoped
callers while preserving the old omitted-argument contract. An omitted
`centre_id` enables the legacy unscoped request without a `centre_id` query
parameter; an explicit `null` remains disabled and uses a distinct query key
to prevent reuse of unscoped cached data; a non-empty centre id remains enabled
and is sent to the API. The reports/seva page and seva dialog still pass their
centre id unchanged.

`operational_placement.py` cannot be restored to `origin/main`: the origin
version imports the misspelled, absent `SevdarStatus` and reads the removed
`Sevadar.deleted_at` field. The current file therefore keeps only the required
compatibility edits: `SevdarStatus` -> `SevadarStatus`, removal of the deleted
field check, and no alias or soft-delete shim. The current model defines
`SevadarStatus.ACTIVE` and has no `deleted_at` field. The exact remaining diff
is six changed lines (three additions, three deletions); placement behaviour is
unchanged for active records.

## Scope-correction verification

Focused affected caller test:

```text
npm run test:component -- --run src/components/sevadars/seva-dialog.test.tsx
Test Files  1 passed (1)
Tests  7 passed (7)
```

Repository checks:

```text
uv run --project apps/backend --locked python scripts/verify_api_contract.py
PASS: API contract artefacts are current
uv run python scripts/validate_docs.py docs
PASS: documentation validated at docs
uv run python scripts/validate_schema_refs.py
PASS: runtime SQL table references match SQLModel declarations
```

Backend checks from `apps/backend`:

```text
uv run --locked ruff check .
All checks passed!
uv run --locked ruff format --check .
412 files already formatted
uv run --locked mypy app
Success: no issues found in 386 source files
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests -q
[100%] (all tests passed)
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test python -m app.cli verify-test-database
PASS: disposable SQLite database path verified: .../apps/backend/.local/test-sims.db
uv run --locked --env-file .env.test alembic heads
0119_person_delete_triggers (head)
```

Disposable migration check:

```text
rm -f /tmp/sims-task9-scope.db && DB_URL=sqlite:////tmp/sims-task9-scope.db APP_ENV=test uv run --locked --env-file .env.test alembic upgrade head
... all migrations through 0119_person_delete_triggers ...
DB_URL=sqlite:////tmp/sims-task9-scope.db APP_ENV=test uv run --locked --env-file .env.test alembic current
0119_person_delete_triggers (head)
```

Frontend checks from `apps/frontend`:

```text
npm run contract:check
exit 0
npm run lint
exit 0
npm run typecheck
exit 0
npm test -- --run
Test Files 8 passed (8); Tests 39 passed (39)
Test Files 15 passed (15); Tests 68 passed (68)
npm run format
All matched files use Prettier code style!
npm run build
Compiled successfully; TypeScript and static page generation completed.
```

## Scope-correction self-review

- `git diff origin/main` shows no allocation page changes.
- `operational_placement.py` contains no `SevdarStatus`, `deleted_at`, alias,
  or soft-delete compatibility path.
- Centre-scoped reports/seva and seva-dialog callers remain explicit; omitted
  full-tree callers retain the pre-change unscoped request.
- No allocation or placement behaviour was changed.
- The disposable migration used `/tmp/sims-task9-scope.db`; development
  `db.sqlite3` was not used.
- Existing unrelated worktree changes were not staged for this correction.

Browser smoke after the correction:

```text
npm run test:e2e:harness
Running 24 tests using 1 worker
24 passed (1.9m)
```
## Commit integrity and final verification

At HEAD `3c0ad19`, the exact dirty state was:

```text
git status --short --branch
branch feat/sims-v2-uat-domain-work
staged 0, unstaged 98, untracked 0
git diff --stat
98 files changed, 1154 insertions(+), 501 deletions(-)
```

The dirty patch was branch-owned passing-state work left outside the earlier
Task 9 repair commits. It was classified as:

- approved backend domain, API, migration, model, service, storage and fixture
  changes;
- affected backend tests updated for the approved field ownership, enum,
  catalogue-scope and deletion contracts;
- approved frontend UAT behaviour, error-state polish and affected tests;
- required formatter output across the touched backend and frontend files; and
- regenerated OpenAPI contract artefacts.

No accidental tracked or untracked tool artefacts were present. The two
allocation page files were not part of the dirty patch and remain byte-for-byte
equal to `origin/main`. `operational_placement.py` was already committed in
`3c0ad19`; its only remaining branch diff is the required `SevadarStatus` and
removed-`deleted_at` compatibility propagation, with placement behaviour
unchanged.

The complete dirty patch was committed atomically:

```text
e8b54b0 fix(task9): commit passing state
98 files changed, 1154 insertions(+), 501 deletions(-)
```

Post-commit checks:

```text
git status --short --branch
## feat/sims-v2-uat-domain-work
git diff --check
<no output>
git diff --exit-code
<no output>
git status --porcelain=v1 | wc -l
0
```

Repository:

```text
uv run --project apps/backend --locked python scripts/verify_api_contract.py
PASS: API contract artefacts are current
uv run python scripts/validate_docs.py docs
PASS: documentation validated at docs
uv run python scripts/validate_schema_refs.py
PASS: runtime SQL table references match SQLModel declarations
```

Backend:

```text
uv run --locked ruff check .
All checks passed!
uv run --locked ruff format --check .
412 files already formatted
uv run --locked mypy app
Success: no issues found in 386 source files
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests -q
........................................................................ [ 10%]
........................................................................ [ 20%]
........................................................................ [ 30%]
........................................................................ [ 40%]
........................................................................ [ 50%]
........................................................................ [ 61%]
........................................................................ [ 71%]
........................................................................ [ 81%]
........................................................................ [ 91%]
...........................................................              [100%]
```

Disposable database and migration checks:

```text
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test python -m app.cli verify-test-database
PASS: disposable SQLite database path verified: .../apps/backend/.local/test-sims.db
uv run --locked --env-file .env.test alembic heads
0119_person_delete_triggers (head)
rm -f /tmp/sims-task9-final.db && DB_URL=sqlite:////tmp/sims-task9-final.db APP_ENV=test uv run --locked --env-file .env.test alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade 0118_person_deletion -> 0119_person_delete_triggers, Repair triggers needed by the person deletion mutation window.
DB_URL=sqlite:////tmp/sims-task9-final.db APP_ENV=test uv run --locked --env-file .env.test alembic current
0119_person_delete_triggers (head)
```

Frontend:

```text
npm run contract:check
exit 0
npm run lint
exit 0
npm run typecheck
exit 0
npm test -- --run
Test Files 8 passed (8); Tests 39 passed (39)
Test Files 15 passed (15); Tests 68 passed (68)
npm run format
All matched files use Prettier code style!
npm run build
Compiled successfully; TypeScript and static page generation completed.
```

Browser smoke:

```text
npm run test:e2e:harness
Running 24 tests using 1 worker
24 passed (1.5m)
```

## Final review regression repair

`_build_sangat_detail` now retains the existing `_resolve_seva_area_label`
lookup. It resolves the current active non-noise Seva assignment with the
existing event-type exclusions and populates `SangatDetail.seva_area`. The
Sangat Sevadar summary remains limited to the ownership-safe fields; email,
birth year and current occupation remain excluded.

Focused regression test:

```text
uv run --locked --env-file .env.test pytest app/tests/test_sevadar_profile_export.py::test_sangat_detail_does_not_expose_sevadar_owned_fields -q
.                                                                        [100%]
```

Focused backend checks:

```text
uv run --locked ruff check app/api/routes/sangat.py app/tests/test_sevadar_profile_export.py
All checks passed!
uv run --locked ruff format --check app/api/routes/sangat.py app/tests/test_sevadar_profile_export.py
2 files already formatted
uv run --locked mypy app/api/routes/sangat.py
Success: no issues found in 1 source file
```

## Latest review follow-up

The scoped re-review identified that `_resolve_seva_area_label` selected a
soft-deleted `ACTIVE` Seva before checking the next assignment. The Seva query
now requires `sv.deleted_at IS NULL`, so deleted assignments are skipped before
area-label resolution.

Focused regression (red before the query change):

```text
uv run --locked --env-file .env.test pytest app/tests/test_sevadar_profile_export.py::test_sangat_detail_skips_deleted_active_seva_for_area_label -q
F                                                                        [100%]
E       AssertionError: assert 'Deleted category · Deleted area' == 'Valid category · Valid area'
1 failed
```

Focused regression and static checks (green after the query change):

```text
uv run --locked --env-file .env.test pytest app/tests/test_sevadar_profile_export.py::test_sangat_detail_skips_deleted_active_seva_for_area_label -q
.                                                                        [100%]

uv run --locked ruff check app/api/routes/sangat.py app/tests/test_sevadar_profile_export.py
All checks passed!
uv run --locked ruff format --check app/api/routes/sangat.py app/tests/test_sevadar_profile_export.py
2 files already formatted
uv run --locked mypy app/api/routes/sangat.py
Success: no issues found in 1 source file
```

## Final review finding repairs

The final whole-branch review identified two material defects. Both are
addressed in this follow-up:

- `apps/backend/app/services/person_deletion.py`: cross-centre deletion
  handoff now recomputes the canonical `DuplicateScore` for each candidate and
  requires `is_high` plus the effective threshold. A contact-only 90-point
  candidate cannot create a National Admin handoff. A name-plus-contact
  candidate still creates `PERSON_DELETE_REVIEW_REQUIRED`.
- `apps/frontend/src/lib/api-types.ts` and `apps/frontend/src/lib/sangat-api.ts`:
  added the approved `SangatStatus` union and shared status options/labels.
  Sangat list filtering, edit submission and profile/list labels now use
  `ACTIVE`, `INACTIVE`, `LEFT_COUNTRY`, `OPTOUT`, `MOVED_INTERSTATE` and
  `UNREACHABLE_BY_PHONE`. Retired `DECEASED` and `MOVED` Sangat status
  literals were removed. The remaining `DECEASED` in
  `src/lib/person-deletion-api.ts` is a deletion-reason value, not a Sangat
  status. The generated OpenAPI artefact was not changed because the verified
  API schema remains current and the endpoint already validates the approved
  backend enum values.
- Added backend regression coverage for contact-only non-blocking behaviour
  and genuine name-plus-contact blocking. Added frontend parameterised edit
  coverage for all six approved status values and their labels.

Focused verification:

```text
uv run --locked --env-file .env.test pytest app/tests/test_person_deletion.py -q
13 passed
uv run --locked ruff check app/services/person_deletion.py app/tests/test_person_deletion.py
All checks passed!
uv run --locked ruff format --check app/services/person_deletion.py app/tests/test_person_deletion.py
2 files already formatted
uv run --locked mypy app/services/person_deletion.py
Success: no issues found in 1 source file

npm run contract:check
exit 0
npm run typecheck
exit 0
npx eslint [six changed Sangat/API files]
exit 0
npm run test:component -- --run
Test Files 15 passed (15); Tests 74 passed (74)
npx prettier --check [six changed Sangat/API files]
All matched files use Prettier code style!
```

Final review self-check:

- `git diff --check` passed.
- No allocation, placement, guardrail or instruction files changed.
- The deletion gate uses canonical name-plus-contact scoring and retains the
  existing review privacy behaviour.
- Exact stale literal scan over `apps/frontend/src` found only the unrelated
  deletion reason `DECEASED`; no retired Sangat status literal remains.
- Generated API contract files are unchanged and `contract:check` passes.

## Final re-review residual: Sangat suburb column

The final re-review found that the Sangat table retained the `Suburb` header
but omitted the corresponding row cell, so phone values rendered under the
wrong header. Restored the row cell in
`apps/frontend/src/app/(app)/sangat/page.tsx`:

```tsx
<td>{m.suburb ?? <span className="faint">—</span>}</td>
```

Added the focused `apps/frontend/src/app/(app)/sangat/page.test.tsx` regression.
It verifies that `Glenroy` is in the suburb cell and `0491 570 001` is in the
phone cell. No Sangat ownership/status contracts, labels, filters,
accessibility behaviour or other final-review fixes changed.

Focused regression (red before restoring the row cell):

```text
npx vitest run --config vitest.component.config.ts 'src/app/(app)/sangat/page.test.tsx'
Test Files  1 failed (1)
Tests  1 failed (1)
Expected element to have text content: Glenroy
Received: 0491 570 001
```

Focused checks after the fix:

```text
npx vitest run --config vitest.component.config.ts 'src/app/(app)/sangat/page.test.tsx'
Test Files  1 passed (1)
Tests  1 passed (1)

npx eslint 'src/app/(app)/sangat/page.tsx' 'src/app/(app)/sangat/page.test.tsx'
exit 0

npx prettier --check 'src/app/(app)/sangat/page.tsx' 'src/app/(app)/sangat/page.test.tsx'
Checking formatting...
All matched files use Prettier code style!

npx tsc --noEmit --incremental false --pretty false
exit 0

git diff --check
exit 0
```

Residual adjudication: resolved. Suburb and phone values now render below
their matching headers. The focused regression and scoped frontend checks
pass. No residual Sangat table alignment defect remains.

## Migration 0115 stale temporary-table recovery

### TDD red

Command:

```text
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q -k domain_contracts_recovers_empty_stale_sangat_batch_table
```

Result before the migration guard:

```text
1 failed
sqlalchemy.exc.OperationalError: (sqlite3.OperationalError) table _alembic_tmp_sangat already exists
```

### TDD green

Commands:

```text
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q -k domain_contracts_recovers_empty_stale_sangat_batch_table
1 passed

PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q -k 'domain_contracts and stale_sangat_batch_table'
2 passed

PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q
16 passed

uv run --locked --env-file .env.test alembic heads
0119_person_delete_triggers (head)

DB_URL=sqlite:////tmp/sims-0115-recovery-fresh.db APP_ENV=test uv run --locked --env-file .env.test alembic upgrade head
DB_URL=sqlite:////tmp/sims-0115-recovery-fresh.db APP_ENV=test uv run --locked --env-file .env.test alembic current
0119_person_delete_triggers (head)
```

The regression starts at `0114_merge_certificate_and_role_heads`, inserts one
real Sangat row, creates an empty `_alembic_tmp_sangat`, and confirms 0115
removes only the stale empty table while preserving the row. A second
regression confirms a non-empty stale table raises
`RuntimeError` and remains at revision 0114 with its row intact.

### Docker recovery

The pre-change Docker backend log reported:

```text
Running upgrade 0114_merge_certificate_and_role_heads -> 0115_domain_contracts
sqlite3.OperationalError: table _alembic_tmp_sangat already exists
```

Command after the guard:

```text
docker compose run --rm --no-deps backend sh -c 'uv run --locked alembic upgrade head'
```

The stale-table collision no longer occurred. The existing volume still has
39 Sangat rows and `alembic_version=0114_merge_certificate_and_role_heads`.
The run then stopped on an unrelated pre-existing legacy-data incompatibility:
`sqlite3.IntegrityError: CHECK constraint failed: genderenum` for stored
gender values `F` (12), `M` (12), `O` (8), and `U` (7). The failed attempt
left `_alembic_tmp_sangat` empty; no persistent rows were deleted.

### Self-review

- Guard is SQLite-only and runs inside the existing recovery `try/finally`.
- It checks table existence, counts rows, drops only an empty fixed-name
  Alembic table, and fails loudly for non-empty state.
- Existing foreign-key, trigger, enum, fresh-schema, and revision-order code
  remains unchanged.
- No Docker volume teardown or persistent-data deletion was used.

## Migration 0115 writer-lock review follow-up

The recovery guard now starts a SQLite write transaction with the established
no-op `UPDATE` before counting or dropping `_alembic_tmp_sangat`. The existing
empty/non-empty recovery checks remain unchanged, and a concurrency regression
confirms that a writer starting after the count begins is blocked until the
empty table is dropped.

### TDD red

```text
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q -k domain_contracts_recovery_locks_before_count
F                                                                        [100%]
...
E           assert not True
E            +  where True = wait(timeout=0.2)
E            +    where wait = <threading.Event at 0x110bb5f90: set>.wait
...
1 failed
```

The failure showed that the concurrent writer completed during the count
window, which reproduced the review finding.

### TDD green and checks

```text
PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q -k domain_contracts_recovery_locks_before_count
.                                                                        [100%]
1 passed

PYTEST_FAIL_ON_SKIP=1 uv run --locked --env-file .env.test pytest app/tests/test_schema_integrity.py -q -k 'domain_contracts and (stale_sangat_batch_table or recovery_locks_before_count)'
...                                                                      [100%]
3 passed

uv run --locked ruff check app/alembic/versions/0115_domain_contracts.py app/tests/test_schema_integrity.py
All checks passed!

uv run --locked ruff format --check app/alembic/versions/0115_domain_contracts.py app/tests/test_schema_integrity.py
2 files already formatted

uv run --locked mypy app/alembic/versions/0115_domain_contracts.py app/tests/test_schema_integrity.py
Success: no issues found in 2 source files
```

### Self-review

- The no-op `UPDATE "_alembic_tmp_sangat" SET id = id WHERE 1 = 0` runs after
  existence detection and before the count or drop.
- The lock is SQLite-only because the recovery helper is called only from the
  SQLite branch; non-SQLite migration behaviour is unchanged.
- Non-empty temporary tables still raise the existing `RuntimeError` and are
  never dropped. Existing Sangat-row preservation remains covered.
- The concurrency regression verifies that a late writer cannot insert between
  the count and drop.
- No legacy enum conversion, persistent-volume teardown, migration-ID change,
  or unrelated source change was made.
