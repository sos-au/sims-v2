# Plan 13 Tour EOI Source Capture Evidence

Target SHA: `78c496d7e08fb3605cd9e4e5ef1bc1428f75fcb9`
Recorded: 2026-08-02
Disposition: Package 1 signed source-capture receipt slice PASS; Plan 13 remains active.

## First Red

Repository had no signed Tour EOI source model, receipt migration, source registration
route, bundle validation service or regression coverage. Google Form and Excel remained
outside SIMS authority.

## Scope

- Add centre-scoped source registration for issuer, form, key, algorithm and canonicalisation.
- Add Ed25519 signature, payload hash and bounded canonical-payload validation.
- Add source and bundle database constraints, source/cycle binding and timestamp triggers.
- Add idempotent receipt staging with envelope hashes and concurrent cursor CAS.
- Preserve immutable receipt metadata, including key ID, algorithm, canonicalisation and
  verification key used at intake.
- Quarantine invalid, stale, conflicting, pointer-mismatch and key-rotation submissions.
- Bound pending sequence gaps by count, bytes and intake-time expiry.
- Generate and verify OpenAPI and TypeScript contract artefacts.
- Do not persist raw EOI responses, response-level revisions or resumable chunks in this slice.

## Verification

- `uv run --locked --env-file .env.test pytest --cov=app --cov-report=term-missing --cov-report=xml:coverage.xml`: PASS, 127 tests, 62.70% coverage.
- `uv run --locked ruff check .`: PASS.
- `uv run --locked ruff format --check .`: PASS.
- `uv run --locked mypy app`: PASS.
- `npm run test`: PASS, 3 test files, 5 tests.
- `npm run typecheck`: PASS.
- `npm run contract:check`: PASS.
- `npm run format`: PASS.
- `npm run lint`: PASS, 0 errors; two existing coverage-report warnings.
- `uv run --project apps/backend --locked python scripts/verify_api_contract.py`: PASS.
- `uv run --project apps/backend --locked python scripts/validate_docs.py docs`: PASS.

## Residual Risk

Raw EOI rows, response revision CAS, resumable chunk progress, signed sender timestamps,
scheduled gap expiry, reconciliation, snapshot freeze, eligibility, capacity, allocation,
Excel exchange, Prashad and retention remain unimplemented. Plan 13 remains active and
must not move to `docs/exec-plans/completed/`.
