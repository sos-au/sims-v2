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

The component equivalent was run directly and passed:

```text
npx vitest run --config vitest.component.config.ts ...
Test Files  4 passed (4)
Tests  20 passed (20)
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
- Allocation/placement scope check against `origin/main` found existing branch changes:
  - `apps/frontend/src/app/(app)/allocation/page.tsx`
  - `apps/frontend/src/app/(app)/reports/allocation/page.tsx`
  These pre-date the Task 9 repair commit and were not changed or repaired in this pass. This is a branch-level blocker against the brief's no-allocation/no-placement review criterion.
- `git diff --check`: no whitespace errors.
