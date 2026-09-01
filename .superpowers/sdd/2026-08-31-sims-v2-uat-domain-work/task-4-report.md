# Task 4: Active-Seva integrity and assignment roles

## Scope

Centralised the Active-Seva integrity checks and replaced the retired assignment-role values in backend and frontend consumers. Active Seva now requires a linked Sevadar with status `Active`. A Sevadar with Active Seva cannot be changed to a non-Active status. Existing inconsistent records are not changed automatically.

The approved assignment roles are:

- `SEVADAR`
- `HEAD_SEVADAR`
- `SECOND_INCHARGE`
- `RELIEF_SEVADAR`
- `ASSISTANT_SECRETARY`
- `TREASURER`
- `CONVENOR`
- `SECRETARY`
- `NATIONAL_TREASURER`
- `CHAIRMAN`
- `REPRESENTATIVE`
- `THIRD_INCHARGE`

No person-level role was added. Allocation, placement, QR, attendance, card, rotation and authentication state behaviour was not changed.

## TDD evidence

### RED

Added invariant tests before implementing the guards. The first focused run failed during collection because the required central guard did not exist:

```text
cd apps/backend
uv run pytest app/tests/test_seva_assignment_integrity.py::test_active_seva_requires_active_sevadar app/tests/test_seva_assignment_integrity.py::test_sevadar_with_active_seva_cannot_be_demoted -q
```

Result:

```text
ERROR collecting app/tests/test_seva_assignment_integrity.py
ImportError: cannot import name 'assert_no_active_seva_before_status_change'
```

This was the expected missing-production-interface failure.

### GREEN

Focused backend tests:

```text
cd apps/backend
uv run pytest app/tests/test_seva_assignment_integrity.py app/tests/test_seva_create_explicit_event.py app/tests/test_qr_credentials.py -q
```

Result:

```text
23 passed
```

Focused frontend Seva and role selector tests:

```text
cd apps/frontend
npm test -- --run src/components/sevadars/seva-dialog.test.tsx
```

Result:

```text
Test Files  8 passed (unit)
Tests       39 passed (unit)
Test Files  1 passed (component)
Tests       7 passed (component)
```

The npm wrapper emits warnings because it forwards the component path and `--run` through npm. The requested component file passed.

Generated contract checks:

```text
cd apps/backend
uv run python ../../scripts/verify_api_contract.py --write
uv run python ../../scripts/verify_api_contract.py
```

Result:

```text
PASS: API contract artefacts are current
```

```text
cd apps/frontend
npm run contract:generate
npm run contract:check
```

Result: both commands passed. The TypeScript contract was regenerated after the OpenAPI role filter changed.

## Changes

- Added `assert_sevadar_active_for_seva` and `assert_no_active_seva_before_status_change` to `app/services/seva_service.py`.
- Applied the Active-Seva guard to service creation and activation.
- Replaced the nested Sevadar Seva route's duplicate guard with the central guard.
- Applied the reverse guard before Sevadar status mutations, before any profile/resource changes.
- Updated the Seva report API filter and generated OpenAPI artefacts to the approved 12 assignment roles.
- Updated role labels and selectors in the Seva dialog, rotation board, waitlist rotation modal, report page and shared primitives.
- Updated rotation leader filtering and workbook/profile role display maps for the new assignment codes.
- Updated focused synthetic test fixtures and role assertions to valid current values. The Seva-area fixtures now supply the required centre scope.
- Added backend tests for creation, activation, Active allowance and demotion rejection.
- Added a frontend test that asserts the Seva dialog offers exactly the approved role values.

## Files

- `.superpowers/sdd/2026-08-31-sims-v2-uat-domain-work/task-4-report.md`
- `apps/backend/app/api/routes/reports_seva.py`
- `apps/backend/app/api/routes/sevadars.py`
- `apps/backend/app/services/final_rotation_sheet.py`
- `apps/backend/app/services/seva_service.py`
- `apps/backend/app/services/sevadar_profile_pdf.py`
- `apps/backend/app/tests/test_seva_assignment_integrity.py`
- `apps/backend/app/tests/test_seva_create_explicit_event.py`
- `apps/frontend/src/app/(app)/reports/seva/page.tsx`
- `apps/frontend/src/app/(app)/rotation/[cycleId]/page.tsx`
- `apps/frontend/src/components/primitives.tsx`
- `apps/frontend/src/components/rotation/board.tsx`
- `apps/frontend/src/components/sevadars/seva-dialog.test.tsx`
- `apps/frontend/src/components/sevadars/seva-dialog.tsx`
- `apps/frontend/src/components/waitlist/assign-to-rotation-modal.tsx`
- `packages/api-contracts/openapi.json`
- `packages/api-contracts/openapi-types.ts`

## Self-review

- Active creation rejects Pipeline and all other non-Active statuses with HTTP 422 and the `Active Sevadar` detail.
- Active Seva activation follows the same guard.
- Demotion to `Cancelled`, `On Break`, `Pipeline`, `Closed` or `Blocked` is rejected when non-deleted Active Seva exists.
- A target `Active` status is allowed by the reverse guard.
- Guards do not commit, repair or delete records.
- The route checks the target status before mutating profile fields or sub-resources.
- SevaRole already contained the approved 12 model values from the preceding domain-contract change; this task kept that exact model contract and migrated all stale consumers.
- The application-level authentication role `COORDINATOR` remains unchanged because it is not an assignment role.
- No formatter, linter or project-wide test suite was run, as required by the brief.

## Concerns

- Running `scripts/verify_api_contract.py` from `apps/frontend` without the backend uv environment failed with `ModuleNotFoundError: No module named 'fastapi'`; the same verification passed from `apps/backend` with its uv environment.
- The frontend npm wrapper runs the unit suite before the requested component test and reports npm argument warnings. The requested component test and all wrapper unit tests passed.
- Direct database writes that bypass the service and API are outside the central application guard boundary; existing database integrity triggers continue to protect assignment centre and event-type consistency.
