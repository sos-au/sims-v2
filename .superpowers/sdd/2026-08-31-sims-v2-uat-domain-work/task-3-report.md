# Task 3: Sangat waitlist and Pipeline lifecycle

## Scope

Implemented the Sangat default `SATSANG` waitlist and Sevadar Pipeline lifecycle in the assigned worktree. The implementation preserves Sangat ownership of identity, family, address, phone-tree and waitlist data. Sevadar remains the owner of email, birth year, current occupation, emergency contacts and Sevadar status.

## TDD evidence

### RED

Command:

```text
cd apps/backend
uv run pytest app/tests/test_pipeline.py -q
```

Result:

```text
ERROR collecting app/tests/test_pipeline.py
ModuleNotFoundError: No module named 'app.services.pipeline'
```

The failure was caused by the missing production Pipeline service, not by a test setup error.

A frontend lifecycle test also first failed before the `canSave` guard was implemented:

```text
expect(element).toBeDisabled()
Received element is not disabled
```

This identified that selecting the waitlist did not yet require the three Pipeline fields.

### GREEN

Backend focused tests:

```text
cd apps/backend
uv run pytest app/tests/test_sevadar_registration.py app/tests/test_waitlist_contact_preference.py app/tests/test_pipeline.py -q
```

Result:

```text
14 passed
```

Frontend focused tests:

```text
cd apps/frontend
npm test -- --run src/app/\(app\)/sangat/new/page.test.tsx src/app/\(app\)/sangat/\[sangatId\]/edit/page.test.tsx
```

Result:

```text
Test Files  8 passed (unit)
Tests       39 passed (unit)
Test Files  2 passed (component)
Tests       5 passed (component)
```

The npm wrapper reports a warning because `--run` is forwarded through the wrapper to npm, but the requested component files ran and passed.

Direct full Active registration test:

```text
cd apps/backend
uv run pytest app/tests/test_sevadar_registration.py::test_complete_direct_application_creates_active_sevadar -q
```

Result:

```text
1 passed
```

Contract check:

```text
cd apps/frontend
npm run contract:check
```

Result:

```text
PASS (no output; command exited 0)
```

Backend syntax smoke check:

```text
cd apps/backend
uv run python -m compileall -q app/services/pipeline.py app/api/routes/sangat.py app/api/routes/sevadars.py
```

Result: passed with no output.

## Changes

- Added `app/services/pipeline.py` with:
  - idempotent Pipeline creation/update using only birth year, current occupation and email;
  - default `SATSANG` waitlist activation and reactivation;
  - default-only soft removal with `REMOVED`, `removed_at` and `deleted_at` history;
  - blocked Sevadar rejection;
  - active-Seva status retention;
  - full required-field completion evaluation;
  - under-14 parent/guardian contact requirement;
  - inferred Pipeline-to-Active promotion after a later Sevadar update.
- Updated Sangat routes to pass waitlist Pipeline fields to the transaction service and to expose a linked Sevadar summary with status and the three Pipeline fields. Sangat list/detail waitlist state is scoped to `SATSANG` only.
- Updated Sevadar registration to create Active only when the complete required field set is present. Incomplete direct applications remain Pipeline. Later updates promote a complete Pipeline record.
- Added `GUARDIAN` to emergency contact relationships.
- Added strict waitlist request configuration and a Pipeline field schema.
- Added conditional Pipeline fields and required-field validation to Sangat create/edit forms.
- Added Pipeline and Active promotion feedback to Sevadar create/edit/profile surfaces.
- Updated React Query invalidation for Sangat, Sevadar and waitlist lifecycle changes.
- Improved registration error extraction for structured API messages.
- Regenerated `packages/api-contracts/openapi.json` and `openapi-types.ts`.
- Added backend service, route and completion tests. Added frontend Sangat create/edit tests for conditional Pipeline fields.

## Files

- `apps/backend/app/services/pipeline.py` (new)
- `apps/backend/app/api/routes/sangat.py`
- `apps/backend/app/api/routes/sevadars.py`
- `apps/backend/app/models/sevadar.py`
- `apps/backend/app/models/waitlist.py`
- `apps/backend/app/tests/test_pipeline.py` (new)
- `apps/backend/app/tests/test_sevadar_registration.py`
- `apps/frontend/src/app/(app)/sangat/new/page.tsx`
- `apps/frontend/src/app/(app)/sangat/new/page.test.tsx`
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.tsx`
- `apps/frontend/src/app/(app)/sangat/[sangatId]/edit/page.test.tsx`
- `apps/frontend/src/app/(app)/sevadars/new/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/edit/page.tsx`
- `apps/frontend/src/app/(app)/sevadars/[sevadarId]/page.tsx`
- `apps/frontend/src/lib/people-api.ts`
- `apps/frontend/src/lib/sangat-api.ts`
- `apps/frontend/src/lib/sevadar-registration-api.ts`
- `packages/api-contracts/openapi.json`
- `packages/api-contracts/openapi-types.ts`

## Self-review

- Waitlist creation always leaves the linked record as Pipeline, even when all application fields are present.
- The same linked Sevadar and waitlist row are reused on rechecking; clearing changes only the default `SATSANG` row.
- Other waitlist types are not changed by the Sangat checkbox.
- Existing blocked Sevadars cannot convert. Existing active-Seva status is retained.
- Completion checks centre, title, gender, first name, family name, birth year, occupation, mobile, email and the under-14 parent/guardian condition.
- Alternative phone, initiation, previous occupation, languages, certificates and non-parent emergency contacts remain optional.
- No allocation or placement code was changed.
- No formatter, linter or project-wide test suite was run, as required by the brief.

## Concerns

- The existing frontend npm test wrapper runs all unit tests before the requested component files. The focused component files passed.
- OpenAPI generation was first attempted from the backend directory with the npm command and correctly failed because that directory has no `package.json`; the command was then run from `apps/frontend` and passed.
- The completion service uses the current calendar year because only birth year is stored. Parent/guardian contact requires a non-blank name and phone.

## Review round 1 fixes

### Fix details

- Manual `Active` status requests now check the complete application before
  applying the status. This includes the under-14 parent/guardian contact rule.
  Direct Active registration rejects incomplete applications.
- Sangat waitlist requests now use a strict nested `waitlist` payload. The
  backend passes only supplied nested fields, so checkbox reactivation retains
  existing Pipeline email, birth year and occupation.
- Sangat detail exposes whether the linked Sevadar has Active Seva. The edit
  form skips Pipeline-field validation for that branch and shows a removal
  outcome when clearing the checkbox.
- Active Seva creation rejects non-Active Sevadars.
- Successful Sevadar edits navigate back to the profile.
- Updated focused tests and regenerated both OpenAPI contract artefacts.

### Focused verification

```text
cd apps/backend
uv run pytest app/tests/test_pipeline.py app/tests/test_sevadar_registration.py app/tests/test_waitlist_contact_preference.py -q
16 passed

uv run pytest app/tests/test_sevadar_registration.py::test_manual_active_update_requires_complete_under_fourteen_application -q
1 passed

uv run python -m compileall -q app/api/routes/sangat.py app/api/routes/sevadars.py app/services/pipeline.py
passed with no output

cd apps/frontend
npm test -- --run src/app/\(app\)/sangat/new/page.test.tsx src/app/\(app\)/sangat/\[sangatId\]/edit/page.test.tsx
Test Files 8 passed (unit); Tests 39 passed (unit)
Test Files 2 passed (component); Tests 6 passed (component)

npm run contract:check
passed with no output

cd apps/backend
uv run python ../../scripts/verify_api_contract.py
PASS: API contract artefacts are current
```

The attempted `npm run contract:check` from `apps/backend` failed because that
directory has no `package.json`; the same command passed from `apps/frontend`.

### Self-review

- The request contract no longer exposes Sevadar-owned waitlist fields at the
  top level; extra fields remain forbidden.
- Waitlist changes remain SATSANG-only, do not auto-activate Pipeline records,
  and do not alter allocation or placement.
- Reactivation with `{ "waitlist": { "on_waitlist": true } }` preserves stored
  Pipeline fields; explicitly supplied null values remain invalid.
- Manual Active promotion and direct Active registration both enforce the full
  required field set, including parent/guardian contact for under-14 records.
- Active-Seva waitlist activation retains status and does not require the three
  Pipeline fields.
- No draft/final flag, speculative alias or unrelated queue behaviour was added.
