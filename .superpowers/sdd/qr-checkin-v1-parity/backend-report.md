# Backend QR parity report

## Changed files

- `apps/backend/app/api/routes/attendance.py` — shared sevadar status lookup with SQLite write-lock preservation.
- `apps/backend/app/api/routes/qr_credentials.py` — QR check-out route, checkout audit, inactive-status preview fields, and attendance timestamp.
- `apps/backend/app/models/check_in.py` — preview response fields.
- `apps/backend/app/services/audit_registry.py` — `qr_credential.check_out` action and route coverage entry.
- `apps/backend/app/services/qr_credentials.py` — preview-only resolution of inactive sevadars.
- `apps/backend/app/tests/test_qr_check_out.py` — route coverage for checkout, permissions, scope, rejected resolution, preview status, and timestamp.
- `packages/api-contracts/openapi.json` — regenerated OpenAPI contract.
- `packages/api-contracts/openapi-types.ts` — regenerated TypeScript contract.

## Commits

- `8c394bdb` — `feat(qr): add credential check-out`
- `f4fdb305` — `docs(qr): record backend parity report` (initial report commit)

## Focused tests and output

- `uv run pytest app/tests/test_qr_check_out.py -q`
  - `7 passed`
- `uv run pytest app/tests/test_qr_credentials.py -q`
  - `6 passed`
- `uv run pytest app/tests/test_qr_check_out.py app/tests/test_qr_credentials.py -q`
  - `13 passed`
- `uv run pytest app/tests/test_audit_registry.py -q`
  - `4 passed`
- `uv run pytest app/tests/test_attendance_provenance.py -q`
  - `7 passed`
- `uv run python ../../scripts/verify_api_contract.py` (from `apps/backend`)
  - `PASS: API contract artefacts are current`
- `npm run contract:check --prefix apps/frontend`
  - exited `0`

The new QR tests were run before the production edits and failed with missing route `404`, missing preview field `KeyError`, and inactive preview `404`.

## Review fixes

- `02a0cf9d` — `fix(qr): harden checkout resolution`
- Counted `qr_credential.check_out` in the centre resolution rate limit.
- Re-resolved the credential under the sevadar write lock before checkout.
- Made attendance closure conditional on an open row and mapped races to the exact 409 response; busy writes return a retryable 409 with rejected audit.
- Added query-token rejection coverage and operational-placement preview coverage.
- `uv run pytest app/tests/test_qr_check_out.py app/tests/test_qr_credentials.py app/tests/test_audit_registry.py app/tests/test_attendance_provenance.py -q`
  - `26 passed`

## Contention follow-up

- `8005644d` — `fix(qr): handle checkout contention`
- Wrapped sevadar lock, credential re-resolution, centre lookup, open-row query, and conditional update busy paths with rollback, rejected-resolution audit, and retryable 409 handling.
- Added a focused lock-contention regression test.
- `uv run pytest app/tests/test_qr_check_out.py app/tests/test_qr_credentials.py app/tests/test_audit_registry.py app/tests/test_attendance_provenance.py -q`
  - `27 passed`

## Status rejection follow-up

- `43aac4cb` — `fix(qr): audit checkout status rejection`
- Checkout now rolls back and records `qr_credential.resolve_rejected` when sevadar lock/revalidation raises `HTTPException`, then preserves the original status, detail, and headers while enforcing `Cache-Control: no-store`.
- Added a focused status-rejection regression test.
- `uv run pytest app/tests/test_qr_check_out.py app/tests/test_qr_credentials.py app/tests/test_audit_registry.py app/tests/test_attendance_provenance.py -q`
  - `28 passed`

## Concerns

Full backend/frontend suites, formatters, linters, and unrelated validation were not run, as required by the brief. The root-level contract verification command requires the backend uv environment; the equivalent command was run from `apps/backend` and passed.
